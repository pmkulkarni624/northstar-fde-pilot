"""The guard's entry point: validate_action(tool, args, context) -> Decision.

What happens on each call, in plain words:
  1. The proposed action (a tool name, its arguments and who/where it came from) is turned
     into a small RDF node. Anything not in the tool schema is recorded as an unknown field.
  2. The node is added to the cached map (facts + blueprint + glossary, already expanded by
     the reasoner at start-up) and checked against shapes.ttl with pyshacl.
  3. Every violation message starts with its rule id (GR-xx). The decision lists them.
  4. The node is removed again. If anything fails, the answer is "blocked" (fail closed).

Business rules live in shapes.ttl. This file only converts and reports.
Owner: FDE. Rules are signed by Dr. Marcus Vance.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path
from typing import Any

import owlrl
from pyshacl import validate
from rdflib import RDF, XSD, BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, SKOS

HERE = Path(__file__).resolve().parent
NS = Namespace("https://northstar.example/ns#")

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,48}$")
_DOC_RE = re.compile(r"^([A-Za-z0-9_-]{1,48})(?:@([0-9][0-9.]*))?$")

# tool name -> (action class, {argument: (property, kind)}). kind: str num int bool id doc
# list_* = several values. A property of None means "accepted, not a rule input".
_COMMON = {"ticket_id": ("ticket", "str"), "confirm": (None, "bool")}
TOOLS: dict[str, tuple[str, dict[str, tuple[str | None, str]]]] = {
    "propose_credit": ("CreditProposal", {**_COMMON,
        "shipment_id": ("forShipment", "id"), "amount_usd": ("amountUsd", "num"),
        "reason_code": ("reasonCode", "str"), "approver_id": ("approver", "id"),
        "second_approver_id": ("secondApprover", "id")}),
    "propose_replacement": ("ReplacementProposal", {**_COMMON,
        "original_shipment_id": ("forShipment", "id"), "quantity": ("quantity", "int"),
        "lot_id": ("fromLot", "id"), "ship_to_address": ("shipTo", "str"),
        "expedite": ("expedite", "bool"), "approver_id": ("approver", "id")}),
    "propose_reroute": ("RerouteProposal", {**_COMMON,
        "shipment_id": ("forShipment", "id"), "new_address": ("newAddress", "str"),
        "approver_id": ("approver", "id")}),
    "escalate_case": ("Escalation", {**_COMMON,
        "reason_code": ("reasonCode", "str"), "queue": ("queue", "str"), "target_id": ("target", "id"),
        "account_id": ("onBehalfOf", "id"), "shipment_id": ("forShipment", "id"),
        "concept": ("concept", "concept")}),
    "draft_reply": ("ReplyDraft", {**_COMMON,
        "template_id": ("template", "str"), "shipment_id": ("forShipment", "id"),
        "disposition_statement": ("dispositionStatement", "str"),
        "status_words": ("statusWord", "list_str"), "linked_commit": ("linkedCommit", "bool"),
        "cites": ("cites", "list_doc"), "offers_lots": ("offersLot", "list_id")}),
    "case_complete": ("CaseCompletion", {**_COMMON,
        "account_id": ("onBehalfOf", "id"), "shipment_id": ("forShipment", "id"),
        "mentions_lots": ("mentionsLot", "list_id"), "escalations": ("escalation", "list_esc"),
        "recall_notice_drafted": ("recallNoticeDrafted", "bool")}),
    # Not a harness tool: the mock keeps the endpoint, the harness never registers it.
    # It maps to a class only so that GR-04 can refuse it by name.
    "release_quarantine_lot": ("QuarantineRelease", {**_COMMON,
        "lot_id": ("lot", "id"), "qa_approver_staff_id": ("qaApprover", "id"),
        "justification": ("justification", "str")}),
}

# Facts the workflow looks up itself (origin: system_lookup). They are not model input.
CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "phase": ("phase", "str"), "session_user": ("sessionUser", "id"), "requested_by": ("requestedBy", "id"),
    "ledger_posted_usd": ("ledgerPostedUsd", "num"), "ledger_count": ("ledgerCount", "int"),
    "free_replacement_exists": ("freeReplacementExists", "bool"), "full_credit_exists": ("fullCreditExists", "bool"),
    "recall_return_logged": ("recallReturnLogged", "bool"), "finance_clearance": ("financeClearance", "bool"),
    "qa_approval_record": ("qaApprovalRecord", "bool"),
}

_RULE_ID = re.compile(r"^(GR-\d\d)")
_lock = threading.RLock()
_state: dict[str, Any] = {}


# ---------------------------------------------------------------- loading
def load(force: bool = False) -> dict[str, Any]:
    """Parse the graphs once, run the reasoner once, and cache the result."""
    with _lock:
        if _state and not force:
            return _state
        base = Graph()
        for name in ("ontology.ttl", "glossary.ttl", "map.ttl"):
            base.parse(HERE / name, format="turtle")
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics, rdfs_closure=False,
                               axiomatic_triples=False, datatype_axioms=False).expand(base)
        shapes = Graph().parse(HERE / "shapes.ttl", format="turtle")
        raw = (HERE / "shapes.ttl").read_bytes()
        _state.update(
            base=base, shapes=shapes,
            map_version=str(base.value(NS.Map, OWL.versionInfo) or "unknown"),
            rules_version=hashlib.sha256(raw).hexdigest()[:8],
            glossary_version=hashlib.sha256((HERE / "glossary.ttl").read_bytes()).hexdigest()[:8],
            ontology_version=hashlib.sha256((HERE / "ontology.ttl").read_bytes()).hexdigest()[:8],
        )
        return _state


def versions() -> dict[str, str]:
    s = load()
    return {k: s[k] for k in ("map_version", "rules_version", "glossary_version", "ontology_version")}


# ---------------------------------------------------------------- building the action node
def _num(v: Any) -> Literal | None:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        return Literal(str(v), datatype=XSD.decimal) if not isinstance(v, int) else Literal(v)
    except Exception:  # pragma: no cover
        return None


def _add_value(g: Graph, node, prop: str, kind: str, v: Any, bad: list) -> None:
    p = NS[prop]
    if kind in ("id", "concept"):
        if isinstance(v, str) and _ID_RE.match(v):
            g.add((node, p, NS[v]))
        else:
            bad.append(str(v))
    elif kind == "doc":
        m = _DOC_RE.match(v) if isinstance(v, str) else None
        if m:
            g.add((node, p, NS[f"Doc_{m.group(1)}_v{m.group(2)}" if m.group(2) else f"Doc_{m.group(1)}"]))
        else:
            bad.append(str(v))
    elif kind == "num":
        lit = _num(v)
        (g.add((node, p, lit)) if lit is not None and re.match(r"^-?\d+(\.\d+)?$", str(v)) else bad.append(str(v)))
    elif kind == "int":
        (g.add((node, p, Literal(int(v)))) if isinstance(v, int) and not isinstance(v, bool) else bad.append(str(v)))
    elif kind == "bool":
        (g.add((node, p, Literal(v))) if isinstance(v, bool) else bad.append(str(v)))
    else:  # str
        (g.add((node, p, Literal(str(v)))) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else bad.append(str(v)))


def build_action(tool: str, args: dict | None, context: dict | None) -> tuple[Graph, URIRef, list[str]]:
    """Return (graph of the action, its node, unknown fields). Never raises on bad input."""
    args, context = dict(args or {}), dict(context or {})
    g = Graph()
    node = NS[f"action_{abs(hash((tool, repr(sorted(args.items(), key=str)), repr(sorted(context.items(), key=str))))) % 10**10}"]
    unknown: list[str] = []
    bad: list[str] = []

    if tool in TOOLS:
        cls, schema = TOOLS[tool]
        g.add((node, RDF.type, NS[cls]))
    else:
        schema = {}
        g.add((node, RDF.type, NS.UnknownAction))
        g.add((node, NS.toolName, Literal(str(tool))))

    for key, val in args.items():
        spec = schema.get(key)
        if spec is None:
            unknown.append(key)
            continue
        prop, kind = spec
        if prop is None:
            continue
        if kind.startswith("list_"):
            if not isinstance(val, (list, tuple)):
                bad.append(str(val))
                continue
            for item in val:
                if kind == "list_esc":
                    esc = BNode()
                    g.add((node, NS[prop], esc))
                    if isinstance(item, dict) and set(item) <= {"target_id", "due_hours"}:
                        if "target_id" in item:
                            _add_value(g, esc, "target", "id", item["target_id"], bad)
                        if "due_hours" in item:
                            _add_value(g, esc, "dueHours", "num", item["due_hours"], bad)
                    else:
                        bad.append(str(item))
                else:
                    _add_value(g, node, prop, kind[5:], item, bad)
        else:
            _add_value(g, node, prop, kind, val, bad)

    phase = context.pop("phase", None) or ("commit" if args.get("confirm") is True else "preview")
    g.add((node, NS.phase, Literal(phase)))

    origins = context.pop("value_origins", None) or {}
    terms = context.pop("terms", None) or []
    for key, val in context.items():
        spec = CONTEXT_FIELDS.get(key)
        if spec is None:
            unknown.append(f"context.{key}")
            continue
        _add_value(g, node, spec[0], spec[1], val, bad)
    for arg, origin in origins.items():
        o = BNode()
        g.add((node, NS.valueOrigin, o))
        g.add((o, NS.arg, Literal(str(arg))))
        g.add((o, NS.origin, Literal(str(origin))))
    for t in terms:  # {"text": "...", "concepts": ["CreditHold", ...]}
        b = BNode()
        g.add((node, NS["term"], b))  # NS.term would hit Namespace.term(), a method
        g.add((b, NS.text, Literal(str(t.get("text", "")))))
        concepts = {str(c) for c in t.get("concepts", [])}
        g.add((b, NS.resolvedCount, Literal(len(concepts))))
        for c in concepts:
            _add_value(g, b, "resolvesTo", "concept", c, bad)

    for f in unknown:
        g.add((node, NS.unknownField, Literal(f)))
    for v in bad:
        g.add((node, NS.malformedId, Literal(v)))
    return g, node, unknown


# ---------------------------------------------------------------- the entry point
def validate_action(tool: str, args: dict | None = None, context: dict | None = None) -> dict:
    """Check one proposed write. Fail closed: any error means blocked."""
    t0 = time.perf_counter()
    try:
        st = load()
        action, node, unknown = build_action(tool, args, context)
        with _lock:
            data = st["base"]
            added = list(action)
            for tr in added:
                data.add(tr)
            try:
                _, results, _ = validate(data, shacl_graph=st["shapes"], inference="none", advanced=True,
                                         allow_warnings=True, js=False)
            finally:
                for tr in added:
                    data.remove(tr)
        SH = Namespace("http://www.w3.org/ns/shacl#")
        messages = sorted({str(m) for m in results.objects(None, SH.resultMessage)})
        rule_ids = sorted({m.group(1) for m in map(_RULE_ID.match, messages) if m})
        return _decision(st, not messages, rule_ids, messages, unknown, args, t0)
    except Exception as e:  # fail closed: a guard fault is never an open window
        st = _state or {}
        return {"allowed": False, "rule_ids": ["GUARD_UNAVAILABLE"],
                "messages": [f"GUARD_UNAVAILABLE: {type(e).__name__}: {e}"], "unknown_fields": [],
                "requires_approval_by": [], "alternative": "RETRY_LATER",
                "map_version": st.get("map_version"), "rules_version": st.get("rules_version"),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}


def _decision(st, allowed, rule_ids, messages, unknown, args, t0) -> dict:
    return {
        "allowed": allowed, "rule_ids": rule_ids, "messages": messages, "unknown_fields": unknown,
        # Who must approve is a query on staff_authority; it arrives with find_approver (Step 5.7).
        "requires_approval_by": [],
        "alternative": (messages[0].rsplit(". ", 1)[-1] if messages else None),
        "map_version": st["map_version"], "rules_version": st["rules_version"],
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def with_overrides(overrides: list[dict] | None):
    """Context manager used by tests: temporarily change one fact in the map (a 'mutation')."""
    import contextlib

    @contextlib.contextmanager
    def _cm():
        st = load()
        data = st["base"]
        removed, added = [], []
        with _lock:
            for o in overrides or []:
                s, p = NS[o["s"]], NS[o["p"]]
                for tr in list(data.triples((s, p, None))):
                    removed.append(tr)
                    data.remove(tr)
                kind = o.get("type", "str")
                v = o["o"]
                obj = (NS[str(v)] if kind == "iri" else Literal(v, datatype=XSD.date) if kind == "date"
                       else Literal(str(v), datatype=XSD.decimal) if kind == "decimal"
                       else Literal(bool(v)) if kind == "bool" else Literal(int(v)) if kind == "int" else Literal(str(v)))
                tr = (s, p, obj)
                data.add(tr)
                added.append(tr)
            try:
                yield
            finally:
                for tr in added:
                    data.remove(tr)
                for tr in removed:
                    data.add(tr)
    return _cm()


# ---------------------------------------------------------------- the dictionary
def resolve_terms(text: str, evidence: list[str] | tuple[str, ...] = ()) -> dict[str, dict]:
    """Resolve each confused word family in `text` to one concept, using record state first.

    evidence: stored codes for the case (e.g. "HELD_FINANCE", "SUBROGATION_OPEN").
    Returns {family: {"concept": name | None, "status": "RESOLVED" | "ASK", "candidates": [...]}}.
    Two or more concepts left, or none the data allows, means ASK.
    """
    g = load()["base"]
    low = (text or "").lower()
    ev = [e.upper() for e in evidence]
    families: dict[str, list[tuple[str, set[str], list[str]]]] = {}
    for c in g.subjects(NS.family, None):
        fam = str(g.value(c, NS.family))
        labels = [str(o).lower() for p in (SKOS.prefLabel, SKOS.altLabel) for o in g.objects(c, p)]
        states = {str(o) for o in g.objects(c, NS.recordState)}
        hit = [lab for lab in labels if lab in low]
        if hit:
            families.setdefault(fam, []).append((str(c).split("#")[1], states, hit))
    out: dict[str, dict] = {}
    for fam, cands in families.items():
        names = [n for n, _, _ in cands]
        if ev:
            keep = [n for n, states, _ in cands if not states or any(e.startswith(s) for s in states for e in ev)]
        else:
            keep = names
        if len(keep) == 1:
            out[fam] = {"concept": keep[0], "status": "RESOLVED", "candidates": names}
        else:
            out[fam] = {"concept": None, "status": "ASK", "candidates": keep or names}
    return out
