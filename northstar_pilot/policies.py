"""Policy document registry and retrieval over the SOPs and memos.

* The registry (policies/registry.yaml) says which documents exist, their
  version and status. Only CURRENT, citable documents can ever be retrieved
  (NE-8, K3). Files in client_data/policies_and_sops/ that are not in the
  registry, and registry entries with no file, are a load error, so an
  unregistered document can never be cited.
* Each Markdown file is chunked on its ``##`` headings. Every chunk keeps
  doc_id, version and section. A document with no version in its header
  (memos, handbook) carries its date as the version.
* ``retrieve(query, region, k=3)`` filters to CURRENT chunks for the region or
  GLOBAL, ranks with BM25, and puts a matching regional addendum first.
* ``get_document(doc_id, version)`` reports the status of a version a customer
  cites and what superseded it.

This module finds text. It does not decide anything: business rules live in
guard.py and excursion.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import yaml
from rank_bm25 import BM25Okapi

from northstar_pilot.data import ROOT

REGISTRY_PATH = ROOT / "policies" / "registry.yaml"
REGIONS = ("US", "EU", "IN", "GLOBAL")

# Regional scope is not in the registry yet. Sections of a regional addendum that
# apply to one region only: {doc_id: {section number: region}}. Everything else is
# GLOBAL. A listed section that no longer exists is a load error.
REGIONAL_SECTIONS: dict[str, dict[str, str]] = {
    "SOP-06": {"2": "EU", "3": "IN"},
}

_STOPWORDS = frozenset(
    "a an and are as at be by for from has have if in is it its of on or that the "
    "this to was we what when which with you your our can do does not no".split()
)


class PolicyError(Exception):
    """The registry or the policy files are inconsistent."""


# ------------------------------------------------------------------ types

@dataclass(frozen=True)
class Chunk:
    doc_id: str
    version: str            # the document version, or its date when it has none
    version_kind: str       # "version" | "date"
    file: str
    section: str            # heading text, e.g. "2. Hard Evaluation Rules"
    section_no: Optional[str]
    text: str               # heading + body
    status: str
    region: str             # US | EU | IN | GLOBAL

    @property
    def citation(self) -> str:
        v = f"v{self.version}" if self.version_kind == "version" else f"({self.version})"
        s = f" §{self.section_no}" if self.section_no else f" {self.section}"
        return f"{self.doc_id} {v}{s}"


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    regional: bool          # a regional addendum matching the requested region


@dataclass(frozen=True)
class _Doc:
    doc_id: str
    version: Optional[str]
    file: str
    title: str
    status: str
    citable: bool
    date: Optional[date]
    date_kind: Optional[str]
    superseded_by: Optional[str]
    supersedes: Optional[str]

    @property
    def version_label(self) -> str:
        return self.version if self.version else (self.date.isoformat() if self.date else "undated")

    @property
    def version_kind(self) -> str:
        return "version" if self.version else "date"


# --------------------------------------------------------------- chunking

_H2 = re.compile(r"^##(?!#)\s+(.*\S)\s*$")
_SECTION_NO = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+")


def _split_sections(markdown: str) -> list[tuple[str, str]]:
    """[(heading, body)] on ``##`` headings. The preamble before the first one
    (title and metadata bullets) is not a section and is not returned."""
    sections: list[tuple[str, list[str]]] = []
    for line in markdown.splitlines():
        m = _H2.match(line)
        if m:
            sections.append((m.group(1), []))
        elif sections:
            sections[-1][1].append(line)
    return [(h, "\n".join(body).strip()) for h, body in sections]


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


# ------------------------------------------------------------------ index

def _norm_version(v) -> Optional[str]:
    if v is None:
        return None
    v = str(v).strip()
    return v[1:] if v[:1] in ("v", "V") and v[1:2].isdigit() else v


class PolicyIndex:
    """Registry + chunks + BM25. One instance per registry/folder pair."""

    def __init__(self, registry_path: Path | str = REGISTRY_PATH,
                 docs_dir: Path | str | None = None):
        registry_path = Path(registry_path)
        try:
            reg = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            raise PolicyError(f"cannot read registry {registry_path}: {e}") from e
        if not isinstance(reg, dict) or not reg.get("documents"):
            raise PolicyError("registry has no documents")
        self.docs_dir = Path(docs_dir) if docs_dir else ROOT / reg["directory"]
        self.docs: list[_Doc] = [self._doc(d) for d in reg["documents"]]
        self._check_files()
        self.chunks: list[Chunk] = [c for d in self.docs for c in self._chunks(d)]
        self._bm25: dict[str, tuple[list[Chunk], BM25Okapi]] = {}

    # ----- loading

    @staticmethod
    def _doc(d: dict) -> _Doc:
        try:
            return _Doc(
                doc_id=d["doc_id"], version=_norm_version(d.get("version")), file=d["file"],
                title=d.get("title", ""), status=d["status"], citable=bool(d["citable"]),
                date=d.get("date"), date_kind=d.get("date_kind"),
                superseded_by=d.get("superseded_by"), supersedes=d.get("supersedes"))
        except KeyError as e:
            raise PolicyError(f"registry entry {d.get('file', d)!r} is missing {e}") from e

    def _check_files(self) -> None:
        listed = [d.file for d in self.docs]
        if len(listed) != len(set(listed)):
            raise PolicyError("registry lists a file twice")
        on_disk = {p.name for p in self.docs_dir.glob("*.md")}
        if missing := sorted(set(listed) - on_disk):
            raise PolicyError(f"registry files not found in {self.docs_dir}: {missing}")
        if extra := sorted(on_disk - set(listed)):
            raise PolicyError(f"files not in the registry (cannot be cited): {extra}")

    def _chunks(self, d: _Doc) -> list[Chunk]:
        text = (self.docs_dir / d.file).read_text(encoding="utf-8")
        regional = REGIONAL_SECTIONS.get(d.doc_id, {})
        seen: set[str] = set()
        out = []
        for heading, body in _split_sections(text):
            m = _SECTION_NO.match(heading)
            no = m.group(1) if m else None
            if no in regional:
                seen.add(no)
            out.append(Chunk(
                doc_id=d.doc_id, version=d.version_label, version_kind=d.version_kind,
                file=d.file, section=heading, section_no=no, text=f"{heading}\n{body}",
                status=d.status, region=regional.get(no, "GLOBAL") if no else "GLOBAL"))
        if d.status == "CURRENT" and (gone := set(regional) - seen):
            raise PolicyError(f"{d.doc_id}: regional sections {sorted(gone)} not found")
        if not out:
            raise PolicyError(f"{d.file}: no '##' sections to chunk")
        return out

    # ----- retrieval

    def _eligible(self, region: str) -> tuple[list[Chunk], BM25Okapi]:
        if region not in self._bm25:
            keep = [c for c in self.chunks
                    if c.status == "CURRENT" and c.region in (region, "GLOBAL")
                    and self._doc_for(c).citable]
            self._bm25[region] = (keep, BM25Okapi([_tokens(c.text) for c in keep]))
        return self._bm25[region]

    def _doc_for(self, c: Chunk) -> _Doc:
        return next(d for d in self.docs if d.file == c.file)

    def retrieve(self, query: str, region: str, k: int = 3) -> list[Hit]:
        """Top-k CURRENT chunks for the region (or GLOBAL), best first.

        A chunk from a regional addendum for this region that matches the query
        (score > 0) is placed ahead of every GLOBAL chunk. Raises ValueError for
        a bad region, empty query or k < 1.
        """
        region = (region or "").strip().upper()
        if region not in REGIONS:
            raise ValueError(f"region must be one of {', '.join(REGIONS)}, got {region!r}")
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            raise ValueError("k must be a positive integer")
        q = _tokens(query or "")
        if not q:
            raise ValueError("query has no searchable words")
        chunks, bm25 = self._eligible(region)
        scored = [(c, float(s)) for c, s in zip(chunks, bm25.get_scores(q))]
        scored.sort(key=lambda cs: -cs[1])
        hits = [Hit(c, s, c.region != "GLOBAL" and c.region == region and s > 0) for c, s in scored]
        # stable partition: matching regional addenda first, each group still by score
        return ([h for h in hits if h.regional] + [h for h in hits if not h.regional])[:k]

    # ----- document lookup

    def _resolve(self, ref: Optional[str]) -> Optional[_Doc]:
        """A superseded_by value is a file name or a doc_id (then its CURRENT entry)."""
        if not ref:
            return None
        for d in self.docs:
            if d.file == ref:
                return d
        cur = [d for d in self.docs if d.doc_id == ref and d.status == "CURRENT"]
        return cur[0] if cur else None

    @staticmethod
    def _brief(d: _Doc) -> dict:
        return {"doc_id": d.doc_id, "version": d.version_label, "file": d.file,
                "status": d.status, "effective_date": d.date}

    def get_document(self, doc_id: str, version: Optional[str] = None) -> dict:
        """Status of one document version, and what superseded it.

        ``version=None`` means the CURRENT version. Returns ``{"ok": True, ...}`` or
        ``{"ok": False, "code": "NOT_FOUND", ...}``. For a version that is not
        current, ``cite_instead`` names the document to cite.
        """
        want = _norm_version(version)
        same = [d for d in self.docs if d.doc_id == (doc_id or "").strip()]
        if not same:
            return _not_found(f"no document '{doc_id}'")
        if want is None:
            pick = [d for d in same if d.status == "CURRENT"] or same
        else:
            pick = [d for d in same if want in (d.version, d.version_label)]
        if not pick:
            known = ", ".join(d.version_label for d in same)
            return _not_found(f"{doc_id} has no version '{version}' (known: {known})")
        d = pick[0]
        succ = self._resolve(d.superseded_by)
        out = {"ok": True, "doc_id": d.doc_id, "version": d.version_label, "file": d.file,
               "title": d.title, "status": d.status, "citable": d.citable,
               "effective_date": d.date,
               "superseded_by": self._brief(succ) if succ else None,
               "cite_instead": None}
        if d.status != "CURRENT":
            if succ:
                out["cite_instead"] = f"{succ.doc_id} v{succ.version_label}" if succ.version else succ.doc_id
            out["message"] = (f"{d.doc_id} v{d.version_label} is {d.status}"
                              + (f"; superseded by {succ.doc_id} v{succ.version_label}" if succ and succ.version
                                 else f"; superseded by {succ.doc_id}" if succ else ""))
        return out


def _not_found(message: str) -> dict:
    return {"ok": False, "code": "NOT_FOUND", "message": message, "retryable": False}


# ------------------------------------------------------- module-level API

_default: Optional[PolicyIndex] = None


def default_index() -> PolicyIndex:
    global _default
    if _default is None:
        _default = PolicyIndex()
    return _default


def retrieve(query: str, region: str, k: int = 3) -> list[Hit]:
    return default_index().retrieve(query, region, k)


def get_document(doc_id: str, version: Optional[str] = None) -> dict:
    return default_index().get_document(doc_id, version)
