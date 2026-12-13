"""One trace per ticket: spans, versions, cost. Written to traces/<ticket_id>.json.

Span names follow docs/guardrails_observability.md §6 (invoke_agent, chat <model>,
execute_tool <tool>, guard <tool>, approval <tool>); steps the design gives no name
(intake, classify, lookups, excursion, glossary, retrieve, decide, act, draft) keep the
guide's names. A JSON file is enough for the pilot; the names let it move to
OpenTelemetry or Langfuse later. Nothing here makes a decision.

    tr = Trace("TKT-2026-1009")
    with tr.span("classify", subject="...") as sp:
        sp["intent"] = "..."          # keys set on the span are its outputs
    path = tr.save()

While a span is open its trace is "current", so the guard, the ERP mock and the model
client record their own child spans without the trace being passed to them. Ticket
bodies are never recorded, and emails, licence numbers and staff names are masked when
the file is written (§6 Masking).
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .data import DB_PATH, ROOT

TRACE_DIR = ROOT / "traces"
ROOT_SPAN = "invoke_agent northstar_decision_pack"
SEMCONV = "gen_ai semantic conventions, development status (checked 2026-12-12)"

_CURRENT: contextvars.ContextVar = contextvars.ContextVar("northstar_trace", default=None)


def current() -> Optional["Trace"]:
    return _CURRENT.get()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _jsonable(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return v.model_dump(mode="json")
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


# ---------------------------------------------------------------- masking

_EMAIL = re.compile(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)")


@functools.lru_cache(maxsize=1)
def _sensitive() -> tuple[tuple[str, str], ...]:
    """(text, replacement) pairs from the client records: staff names and licence numbers."""
    pairs: list[tuple[str, str]] = []
    try:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        try:
            for sid, name in con.execute("SELECT staff_id, full_name FROM staff"):
                pairs.append((name, sid))
            for (lic,) in con.execute("SELECT regulatory_licence_id FROM account"):
                if lic and len(lic) > 4:
                    pairs.append((lic, "****" + lic[-4:]))
        finally:
            con.close()
    except sqlite3.Error as e:
        raise RuntimeError(f"cannot load the mask list, refusing to write an unmasked trace: {e}") from e
    return tuple(sorted(pairs, key=lambda p: -len(p[0])))


def _mask_email(m: re.Match) -> str:
    return f"{hashlib.sha256(m.group(1).lower().encode()).hexdigest()[:8]}@{m.group(2)}"


def mask(v: Any) -> Any:
    if isinstance(v, str):
        for text, repl in _sensitive():
            if text in v:
                v = v.replace(text, repl)
        return _EMAIL.sub(_mask_email, v)
    if isinstance(v, dict):
        return {k: mask(x) for k, x in v.items()}
    if isinstance(v, list):
        return [mask(x) for x in v]
    return v


# ---------------------------------------------------------------- versions

def _sha(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        h.update(p.read_bytes() if p.exists() else b"missing")
    return h.hexdigest()[:8]


@functools.lru_cache(maxsize=1)
def versions() -> dict:
    """What rules, facts and code produced a trace. Computed once per process."""
    from . import classify, draft, erp_mock, guard

    g = ROOT / "guardrails"
    m = re.search(r'owl:versionInfo\s+"([^"]+)"', (g / "map.ttl").read_text()) if (g / "map.ttl").exists() else None
    reg = ROOT / "policies" / "registry.yaml"
    as_of = re.search(r"^as_of:\s*(\S+)", reg.read_text(), re.M) if reg.exists() else None
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                                text=True, timeout=5).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        commit = "unknown"
    return {
        "rules_version": guard.rules_version(),
        "map_version": m.group(1) if m else "unknown",
        "policy_registry_version": f"{as_of.group(1) if as_of else 'unknown'}+{_sha(reg)}",
        "glossary_version": _sha(g / "glossary.ttl"),
        "ontology_version": _sha(g / "ontology.ttl"),
        "prompt_version": hashlib.sha256((classify._SYSTEM + draft._SYSTEM).encode()).hexdigest()[:8],
        "tool_registry_version": hashlib.sha256(",".join(erp_mock.TOOL_NAMES).encode()).hexdigest()[:8],
        "answer_key_version": _sha(ROOT / "eval" / "answer_key.yaml"),
        "git_commit": commit,
        "semconv": SEMCONV,
    }


# ---------------------------------------------------------------- spans

class Span(dict):
    """The span's outputs. ``status`` is ok, blocked or error."""

    status = "ok"


class Trace:
    def __init__(self, ticket_id: str, directory: Optional[Path] = None):
        self.ticket_id = ticket_id
        self.directory = Path(directory or os.environ.get("NORTHSTAR_TRACE_DIR") or TRACE_DIR)
        self.meta: dict = {}
        self.spans: list[dict] = [{"span_id": 0, "parent_id": None, "name": ROOT_SPAN, "start": _now(),
                                   "end": None, "inputs": {"gen_ai.conversation.id": ticket_id}, "outputs": {},
                                   "status": "ok"}]
        self._stack: list[int] = [0]

    @property
    def path(self) -> Path:
        return self.directory / f"{self.ticket_id}.json"

    @classmethod
    def load(cls, ticket_id: str, directory: Optional[Path] = None) -> "Trace":
        """Reopen a saved trace so a later step (approval) is added to the same record."""
        tr = cls(ticket_id, directory)
        if tr.path.exists():
            saved = json.loads(tr.path.read_text())
            tr.spans, tr.meta = saved["spans"], saved.get("meta", {})
        return tr

    @contextlib.contextmanager
    def span(self, name: str, **inputs):
        rec = {"span_id": len(self.spans), "parent_id": self._stack[-1], "name": name, "start": _now(),
               "end": None, "inputs": _jsonable(inputs), "outputs": {}, "status": "ok"}
        self.spans.append(rec)
        self._stack.append(rec["span_id"])
        out = Span()
        token = _CURRENT.set(self)
        t0 = time.perf_counter()
        try:
            yield out
        except Exception as e:
            out.status = "error"
            out["error"] = {"type": type(e).__name__, "message": str(e)}
            raise
        finally:
            _CURRENT.reset(token)
            self._stack.pop()
            rec["ms"] = round((time.perf_counter() - t0) * 1000, 2)
            rec["end"], rec["status"], rec["outputs"] = _now(), out.status, _jsonable(dict(out))

    def find(self, prefix: str) -> list[dict]:
        return [s for s in self.spans if s["name"] == prefix or s["name"].startswith(prefix + " ")]

    def to_dict(self) -> dict:
        calls = [s["outputs"] for s in self.find("chat")]
        costs = [c.get("cost_usd") for c in calls]
        root = self.spans[0]
        root["end"] = _now()
        root["status"] = "error" if any(s["status"] == "error" for s in self.spans[1:]) else "ok"
        labels = {
            "session_id": self.ticket_id, **self.meta,
            "model_ids": sorted({c["model"] for c in calls if c.get("model")}),
            "input_tokens": sum(c.get("input_tokens") or 0 for c in calls),
            "output_tokens": sum(c.get("output_tokens") or 0 for c in calls),
            "total_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
            **versions(),
        }
        return mask(_jsonable({"ticket_id": self.ticket_id, "labels": labels, "meta": self.meta, "spans": self.spans}))

    def save(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.to_dict(), indent=2))
        return self.path


def record_guard(tool: str, args: Any, phase: str, result: dict, rules_checked: list[str]) -> None:
    """One ``guard <tool>`` span for a check that already happened. No-op outside a trace."""
    tr = current()
    if tr is None:
        return
    with tr.span(f"guard {tool}", tool=tool, args=args, phase=phase) as sp:
        sp.status = "ok" if result.get("allowed") else "blocked"
        sp.update({"guard.decision": "allowed" if result.get("allowed") else "blocked",
                   "guard.rule_ids": result.get("rule_ids"), "guard.messages": result.get("messages"),
                   "guard.unknown_fields": result.get("unknown_fields"),
                   "guard.requires_approval_by": result.get("requires_approval_by"),
                   "guard.rules_checked": rules_checked, "guard.phase": phase,
                   "rules_version": result.get("rules_version"), "map_version": versions()["map_version"]})


def traced_tool(fn):
    """Record an ERP endpoint call as ``execute_tool <name>`` with its exact arguments and result."""
    import inspect

    sig = inspect.signature(fn)
    writes = "confirm" in sig.parameters

    @functools.wraps(fn)
    def wrapper(*a, **k):
        tr = current()
        if tr is None:
            return fn(*a, **k)
        try:
            bound = sig.bind(*a, **k)
        except TypeError:
            return fn(*a, **k)          # a bad call reports itself through the error contract
        args = {n: v for n, v in bound.arguments.items() if n != "self"}
        phase = ("commit" if args.get("confirm") is True else "preview") if writes else "read"
        with tr.span(f"execute_tool {fn.__name__}", args=args, phase=phase) as sp:
            res = fn(*a, **k)
            sp.status = "ok" if res.get("ok") else ("blocked" if res.get("code") == "GUARD_BLOCKED" else "error")
            sp.update({"result": res, "committed": bool(res.get("committed"))})
        return res

    return wrapper
