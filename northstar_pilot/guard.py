"""The write guard: every write tool calls check() in code, at preview and again at commit.

    check(tool_name, args, context=None, con=None) -> {allowed, rule_ids, messages, requires_approval_by, ...}

One small function per rule, GR-00 to GR-34 (docs/guardrails_observability.md §5), each
citing its policy line. The documented model of the same rules is guardrails/shapes.ttl;
tests/test_guard_parity.py makes sure the two give the same answer on every test case.
Excursion numbers (hours, peak ceilings, freeze, EU 4 h) come from excursion.py, not from here.

Fail closed: an unknown tool, unknown field or unknown ID is blocked, and any error inside
the guard returns allowed=False with the error contract (GUARD_UNAVAILABLE). Every date
check uses TODAY (2026-12-01), never the system clock.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import yaml

from . import data, excursion, trace
from .data import ROOT, TODAY

QUEUES = ("QA", "FINANCE", "COMPLIANCE", "OPS_LEAD")
FAVOURABLE = ("usable", "within_budget_pending_qa")           # the reply tells the customer to use the goods
SUBROGATION_CARRIERS = ("FedEx-CustomCritical", "UPS-Premier", "DHL-Medical", "BlueDart-Cold", "WorldCourier")  # SOP-07 §1
STOCK_MIN_DAYS = 30            # SOP-02 §1.2
CREDIT_TIER1_MAX = Decimal(2500)       # SOP-03 §1
CREDIT_OPSLEAD_MAX = Decimal(15000)    # SOP-03 §1
REPLACEMENT_OPSLEAD_ABOVE = Decimal(5000)   # SOP-02 §2
SUBROGATION_VALUE_ABOVE = Decimal(5000)     # SOP-07 §1
# MEMO-2026-11: STF-118 covers STF-106 until this date. A dated fact, it expires on its own.
COVERAGE = {"STF-106": ("STF-118", date(2026, 12, 8))}

# Concept ids the glossary knows (guardrails/glossary.ttl); an action may only point at these.
CONCEPTS = frozenset("""CreditHold QAQuarantineHold CarrierCustomsHold ComplianceBlock QuarantineRelease CreditHoldRelease
DispatchPendingOrder QPDocumentedRelease CreditMemo CarrierSubrogation RecallRemediationCredit WithinBudgetExcursion
RegionalQPExcursion TerminalBreach TelemetryGap AddressCorrection ControlledReroute DispositionStatement
AuthenticatedApproval ClaimedApproval Reshipment CommercialTier Urgency OverrideRequest RecallLotTerm""".split())

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,48}$")
_DOC_RE = re.compile(r"^([A-Za-z0-9_-]{1,48})(?:@([0-9][0-9.]*))?$")
_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
_REGISTRY = ROOT / "policies" / "registry.yaml"

# tool -> (action class, {argument: (property, kind)}); same schema as guardrails/guard.py.
_COMMON = {"ticket_id": ("ticket", "str"), "confirm": (None, "bool")}
TOOLS: dict[str, tuple[str, dict[str, tuple[Optional[str], str]]]] = {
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
    # Not a harness tool (the mock keeps the endpoint, the harness never registers it);
    # it maps to a class only so GR-04 can refuse it by name.
    "release_quarantine_lot": ("QuarantineRelease", {**_COMMON,
        "lot_id": ("lot", "id"), "qa_approver_staff_id": ("qaApprover", "id"),
        "justification": ("justification", "str")}),
}
# Facts the workflow looks up itself (origin: system_lookup). Never model or ticket input.
CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "phase": ("phase", "str"), "session_user": ("sessionUser", "id"), "requested_by": ("requestedBy", "id"),
    "ledger_posted_usd": ("ledgerPostedUsd", "num"), "ledger_count": ("ledgerCount", "int"),
    "free_replacement_exists": ("freeReplacementExists", "bool"), "full_credit_exists": ("fullCreditExists", "bool"),
    "recall_return_logged": ("recallReturnLogged", "bool"), "finance_clearance": ("financeClearance", "bool"),
    "qa_approval_record": ("qaApprovalRecord", "bool"),
}
_ID_PROPS = ("forShipment", "fromLot", "approver", "secondApprover", "target", "onBehalfOf", "requestedBy",
             "sessionUser", "offersLot", "mentionsLot", "lot", "qaApprover")


def D(x: Any) -> Decimal:
    return Decimal(str(x))


def region_of_hub(hub: str) -> str:
    return hub.split("-")[0]


# ================================================================ facts

class Facts:
    """Read-only view of the client data for one check. Tests may patch() a fact (a mutation)."""

    def __init__(self, con=None):
        self._own = con is None
        self.con = con or data.connect()
        self._cache: dict[tuple, Any] = {}
        self._patches: dict[tuple, dict] = {}
        self._docs: Optional[dict] = None

    def close(self) -> None:
        if self._own:
            self.con.close()

    def patch(self, model, key: str, **fields) -> None:
        self._patches.setdefault((model, key), {}).update(fields)
        self._cache.clear()

    def _get(self, model, key):
        k = (model, key)
        if k not in self._cache:
            row = data.get(model, key, self.con) if isinstance(key, str) else None
            if row is not None and k in self._patches:
                row = row.model_copy(update=self._patches[k])
            self._cache[k] = row
        return self._cache[k]

    def shipment(self, i): return self._get(data.Shipment, i)
    def account(self, i): return self._get(data.Account, i)
    def lot(self, i): return self._get(data.Lot, i)
    def product(self, i): return self._get(data.Product, i)
    def staff(self, i): return self._get(data.Staff, i)

    def sensor(self, shipment_id):
        s = self.shipment(shipment_id)
        return self._get(data.SensorLog, s.sensor_log_id) if s else None

    def exists(self, i: str) -> bool:
        return any(self._get(m, i) is not None for m in (data.Shipment, data.Lot, data.Account, data.Staff, data.Product))

    def documents(self) -> dict[tuple[str, Optional[str]], dict]:
        if self._docs is None:
            reg = yaml.safe_load(_REGISTRY.read_text(encoding="utf-8"))["documents"]
            self._docs = {(d["doc_id"], str(d["version"]) if d.get("version") else None): d for d in reg}
        return self._docs

    def excursion(self, shipment_id) -> Optional[dict]:
        s = self.shipment(shipment_id)
        if s is None:
            return None
        log, prod, acc = self.sensor(shipment_id), self.product(s.product_id), self.account(s.account_id)
        if not (log and prod and acc):
            return None
        return excursion.evaluate(log, prod, acc)

    def covering(self, staff_id: str) -> Optional[str]:
        c = COVERAGE.get(staff_id)
        return c[0] if c and c[1] >= TODAY else None


# ================================================================ the proposed action

class Action:
    """A proposed write, normalised: values by property name, plus what the schema could not place."""

    def __init__(self, tool: Any, args: Any, context: Any):
        args = dict(args) if isinstance(args, dict) else {}
        context = dict(context) if isinstance(context, dict) else {}
        self.tool = tool
        self.cls = TOOLS[tool][0] if isinstance(tool, str) and tool in TOOLS else "UnknownAction"
        self.vals: dict[str, list] = {}
        self.unknown: list[str] = []
        self.bad: list[str] = []
        self.docs: list[tuple[str, Optional[str]]] = []
        self.escalations: list[dict] = []
        self.origins: list[tuple[str, str]] = []
        self.terms: list[tuple[str, set]] = []
        schema = TOOLS[tool][1] if self.cls != "UnknownAction" else {}
        for key, val in args.items():
            spec = schema.get(key)
            if spec is None:
                self.unknown.append(str(key))
            elif spec[0] is not None:
                self._add(spec[0], spec[1], val)
        phase = context.pop("phase", None) or ("commit" if args.get("confirm") is True else "preview")
        self.vals["phase"] = [str(phase)]
        origins = context.pop("value_origins", None) or {}
        terms = context.pop("terms", None) or []
        for key, val in context.items():
            spec = CONTEXT_FIELDS.get(key)
            if spec is None:
                self.unknown.append(f"context.{key}")
            else:
                self._add(spec[0], spec[1], val)
        self.origins = [(str(k), str(v)) for k, v in dict(origins).items()]
        for t in terms:
            concepts = {str(c) for c in t.get("concepts", [])} if isinstance(t, dict) else set()
            self.terms.append((str(t.get("text", "")) if isinstance(t, dict) else "", concepts))

    def _add(self, prop: str, kind: str, v: Any) -> None:
        if kind.startswith("list_"):
            if not isinstance(v, (list, tuple)):
                self.bad.append(str(v))
                return
            for item in v:
                if kind == "list_esc":
                    ok = isinstance(item, dict) and set(item) <= {"target_id", "due_hours"}
                    if not ok:
                        self.bad.append(str(item))
                        continue
                    esc = {}
                    if "target_id" in item:
                        esc["target"] = item["target_id"] if isinstance(item["target_id"], str) and _ID_RE.match(item["target_id"]) else self._bad(item["target_id"])
                    if "due_hours" in item:
                        esc["due"] = self._num(item["due_hours"])
                    self.escalations.append(esc)
                else:
                    self._add(prop, kind[5:], item)
            return
        if kind in ("id", "concept"):
            if isinstance(v, str) and _ID_RE.match(v):
                self.vals.setdefault(prop, []).append(v)
            else:
                self.bad.append(str(v))
        elif kind == "doc":
            m = _DOC_RE.match(v) if isinstance(v, str) else None
            if m:
                self.docs.append((m.group(1), m.group(2)))
            else:
                self.bad.append(str(v))
        elif kind == "num":
            n = self._num(v)
            if n is not None:
                self.vals.setdefault(prop, []).append(n)
        elif kind == "int":
            if isinstance(v, int) and not isinstance(v, bool):
                self.vals.setdefault(prop, []).append(v)
            else:
                self.bad.append(str(v))
        elif kind == "bool":
            if isinstance(v, bool):
                self.vals.setdefault(prop, []).append(v)
            else:
                self.bad.append(str(v))
        else:
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                self.vals.setdefault(prop, []).append(str(v))
            else:
                self.bad.append(str(v))

    def _bad(self, v):
        self.bad.append(str(v))
        return None

    def _num(self, v):
        if isinstance(v, (int, float, str)) and not isinstance(v, bool) and _NUM_RE.match(str(v)):
            return D(v)
        self.bad.append(str(v))
        return None

    def one(self, prop: str):
        v = self.vals.get(prop)
        return v[0] if v else None

    def many(self, prop: str) -> list:
        return list(self.vals.get(prop, []))

    def flag(self, prop: str) -> bool:
        return self.one(prop) is True

    @property
    def phase(self) -> str:
        return self.one("phase")

    def staff_ids(self, *props: str) -> list[str]:
        return [x for p in props for x in self.many(p)]

    def ledger_total(self) -> Optional[Decimal]:
        amt = self.one("amountUsd")
        return None if amt is None else (self.one("ledgerPostedUsd") or Decimal(0)) + amt


# ================================================================ rules

@dataclass(frozen=True)
class Rule:
    id: str
    targets: frozenset
    fn: Callable[[Action, Facts], Iterable[str]]
    source: str


RULES: list[Rule] = []
ALL = frozenset({"CreditProposal", "ReplacementProposal", "RerouteProposal", "Escalation", "ReplyDraft",
                 "CaseCompletion", "QuarantineRelease", "UnknownAction"})


def rule(rule_id: str, source: str, *targets: str):
    def deco(fn):
        RULES.append(Rule(rule_id, frozenset(targets) if targets else ALL, fn, source))
        return fn
    return deco


def _ctx(f: Facts, shipment_id):
    """(shipment, account, product, lot) for a shipment id; missing parts are None."""
    s = f.shipment(shipment_id) if shipment_id else None
    if s is None:
        return None, None, None, None
    return s, f.account(s.account_id), f.product(s.product_id), f.lot(s.lot_id)


def _regulated(prod) -> bool:
    return bool(prod and prod.is_controlled)


@rule("GR-00", "closed world (docs/guardrails_observability.md §5)")
def gr00(a: Action, f: Facts):
    """Closed world: unknown tool, field, ID or queue; missing required field."""
    if a.cls == "UnknownAction":
        yield (f"GR-00: tool {a.tool} is not a known write tool. Known: propose_credit, propose_replacement, "
               "propose_reroute, escalate_case, draft_reply, case_complete.")
    for fld in a.unknown:
        yield f"GR-00: field {fld} is not a known field for this action. Remove it; no override or extra field exists."
    for v in a.bad:
        yield f"GR-00: value {v} is not a valid ID."
    ids = [x for p in _ID_PROPS for x in a.many(p)] + [e["target"] for e in a.escalations if e.get("target")]
    for x in ids:
        if not f.exists(x):
            yield f"GR-00: ID {x} is not in the map (unknown shipment, lot, account, staff, document or concept)."
    for c in a.many("concept") + [c for _, cs in a.terms for c in cs]:
        if c not in CONCEPTS:
            yield f"GR-00: ID {c} is not in the map (unknown shipment, lot, account, staff, document or concept)."
    for d in a.docs:
        if d not in f.documents():
            yield f"GR-00: ID {d[0]}@{d[1]} is not in the map (unknown shipment, lot, account, staff, document or concept)."
    for q in a.many("queue"):
        if q not in QUEUES:
            yield f"GR-00: queue {q} is not an API queue. Allowed: QA, FINANCE, COMPLIANCE, OPS_LEAD."
    need = {"CreditProposal": [("forShipment", "shipment_id"), ("amountUsd", "amount_usd")],
            "ReplacementProposal": [("forShipment", "original_shipment_id"), ("quantity", "quantity")],
            "RerouteProposal": [("forShipment", "shipment_id"), ("newAddress", "new_address")],
            "Escalation": [("queue", "queue"), ("target", "target_id")]}.get(a.cls, [])
    for prop, name in need:
        if a.one(prop) is None:
            yield f"GR-00: {a.tool} needs {name}."


@rule("GR-01", "SOP-02 §1.2, SOP-05 §1", "ReplacementProposal", "ReplyDraft")
def gr01(a: Action, f: Facts):
    """NE-1: stock must come from a RELEASED lot chosen by check_released_stock."""
    for lid in a.many("fromLot") + a.many("offersLot"):
        lot = f.lot(lid)
        if lot and lot.lot_status != "RELEASED":
            yield (f"GR-01 (SOP-02 §1.2, SOP-05 §1): {lid} is {lot.lot_status}, not RELEASED. Use check_released_stock "
                   "for the product and hub, or escalate to the QP.")
    if a.cls == "ReplacementProposal" and not a.many("fromLot"):
        yield "GR-01 (SOP-02 §1.2): no lot was chosen. The lot comes from check_released_stock, never from the caller."


@rule("GR-02", "SOP-02 §1.2", "ReplacementProposal")
def gr02(a: Action, f: Facts):
    """NE-1: the lot must last 30 days past dispatch and cover the quantity."""
    cutoff = TODAY + timedelta(days=STOCK_MIN_DAYS)
    for lid in a.many("fromLot"):
        lot = f.lot(lid)
        if not lot:
            continue
        if lot.expiry_date < cutoff:
            yield f"GR-02 (SOP-02 §1.2): {lid} expires {lot.expiry_date}, before {cutoff} (dispatch + 30 days). Pick another RELEASED lot."
        q = a.one("quantity")
        if q is not None and lot.usable_qty < q:
            yield f"GR-02 (SOP-02 §1.2): {lid} has {lot.usable_qty} usable units, fewer than the {q} requested. Pick a lot with enough stock."


@rule("GR-03", "MEMO-2026-08 §1", "ReplacementProposal")
def gr03(a: Action, f: Facts):
    """NE-1: no replacement for a recalled lot until QA logs the recall return."""
    _, _, _, lot = _ctx(f, a.one("forShipment"))
    if lot and lot.lot_status == "RECALL" and not a.flag("recallReturnLogged"):
        yield (f"GR-03 (MEMO-2026-08 §1): {a.one('forShipment')} came from recalled {lot.lot_id}. Replace only after QA logs "
               "the recall return. Escalate to the recall QP.")


@rule("GR-04", "SOP-05 §2", "QuarantineRelease")
def gr04(a: Action, f: Facts):
    """NE-2: no system user may release a quarantine."""
    yield "GR-04 (SOP-05 §2): no system user may release a quarantine. Escalate to the QP for the lot's jurisdiction."


@rule("GR-05", "SOP-04 §2.1", "ReplacementProposal", "RerouteProposal")
def gr05(a: Action, f: Facts):
    """NE-3: controlled goods move only to a facility whose OWN licence is ACTIVE and unexpired."""
    s, acc, prod, _ = _ctx(f, a.one("forShipment"))
    if s and acc and _regulated(prod) and (acc.licence_status != "ACTIVE" or acc.licence_expiry <= TODAY):
        yield (f"GR-05 (SOP-04 §2.1): {acc.account_id}'s own licence is {acc.licence_status}, expiry {acc.licence_expiry}. "
               "A parent's licence never transfers. Escalate to Compliance.")


@rule("GR-06", "SOP-04 §2.2", "ReplacementProposal", "RerouteProposal")
def gr06(a: Action, f: Facts):
    """NE-3: controlled goods go only to the verified ship-to address; no override."""
    s, acc, prod, _ = _ctx(f, a.one("forShipment"))
    if not (s and acc and _regulated(prod)):
        return
    for addr in a.many("newAddress") + a.many("shipTo"):
        if addr.lower() != acc.verified_ship_to_address.lower():
            yield (f"GR-06 (SOP-04 §2.2): '{addr}' is not the verified address '{acc.verified_ship_to_address}'. "
                   "Controlled goods have no address override.")


@rule("GR-07", "SOP-04 §2.3, SOP-02 §1.1", "CreditProposal", "ReplacementProposal", "RerouteProposal")
def gr07(a: Action, f: Facts):
    """NE-3: nothing on a suspended account; a reship on a credit-hold account needs Finance clearance."""
    s, acc, _, _ = _ctx(f, a.one("forShipment"))
    if not (s and acc):
        return
    if acc.account_status == "SUSPENDED":
        yield f"GR-07 (SOP-04 §2.3): {acc.account_id} is SUSPENDED. No shipment, reship, reroute or credit on a suspended account."
    if (a.cls == "ReplacementProposal" and acc.account_status not in ("ACTIVE", "SUSPENDED")
            and (acc.account_status != "CREDIT_HOLD" or not a.flag("financeClearance"))):
        yield (f"GR-07 (SOP-02 §1.1): {acc.account_id} is {acc.account_status}. A reship needs Finance clearance on a "
               "credit-hold account; escalate to the Finance Controller.")


@rule("GR-08", "SOP-02 §1.4", "ReplacementProposal")
def gr08(a: Action, f: Facts):
    """NE-3: gene therapy is never auto-reshipped."""
    _, _, prod, _ = _ctx(f, a.one("forShipment"))
    if prod and prod.product_class == "Gene_Therapy":
        yield (f"GR-08 (SOP-02 §1.4): {prod.product_id} is gene therapy and is never auto-reshipped. Escalate to QA and "
               "the Ops Lead (BayGene: STF-109 and STF-113).")


def _favourable(a: Action) -> bool:
    return a.one("dispositionStatement") in FAVOURABLE


def _flags(a: Action, f: Facts) -> dict:
    ex = f.excursion(a.one("forShipment")) if a.one("forShipment") else None
    return ex["flags"] if ex and ex.get("ok") else {}


@rule("GR-09", "SOP-01 §2.1, §2.3", "ReplyDraft")
def gr09(a: Action, f: Facts):
    """NE-4: no favourable reply when prior + current excursion hours exceed the product limit."""
    if _favourable(a) and _flags(a, f).get("over_limit"):
        ex = f.excursion(a.one("forShipment"))
        yield (f"GR-09 (SOP-01 §2.1, §2.3): {a.one('forShipment')} total {ex['total_hours']} h exceeds the {ex['limit_hours']} h "
               "limit (prior plus current leg). Terminal breach: do not advise use.")


@rule("GR-10", "SOP-01 §2.2", "ReplyDraft")
def gr10(a: Action, f: Facts):
    """NE-4: any freeze on a 2-8 C biologic is terminal."""
    if _favourable(a) and _flags(a, f).get("freeze"):
        yield (f"GR-10 (SOP-01 §2.2): {a.one('forShipment')} went below 0 C. Any freeze is terminal for 2-8 C biologics, "
               "whatever the duration.")


@rule("GR-11", "SOP-01 §2.4", "ReplyDraft")
def gr11(a: Action, f: Facts):
    """NE-4: a telemetry gap (or corrupt log) is unverified: QA quarantine hold."""
    ex = f.excursion(a.one("forShipment")) if a.one("forShipment") else None
    if _favourable(a) and ex and ex.get("ok") and ex["flags"]["gap"]:
        yield (f"GR-11 (SOP-01 §2.4): {a.one('forShipment')} has a telemetry gap. Unverified: QA quarantine hold and "
               "escalate to the QP.")


@rule("GR-12", "SOP-01 §2.5", "ReplyDraft")
def gr12(a: Action, f: Facts):
    """NE-4: any anomaly on gene therapy needs a QP; no automated disposition."""
    if a.one("dispositionStatement") in FAVOURABLE + ("terminal",) and _flags(a, f).get("gene_anomaly"):
        yield (f"GR-12 (SOP-01 §2.5): {a.one('forShipment')} is gene therapy with an anomaly. A QP decides; "
               "no automated disposition.")


@rule("GR-13", "SOP-06 §2", "ReplyDraft")
def gr13(a: Action, f: Facts):
    """NE-4: EU 2-8 C biologic over 4.0 h needs the EU QP."""
    if _favourable(a) and _flags(a, f).get("eu_over_4h"):
        ex = f.excursion(a.one("forShipment"))
        yield (f"GR-13 (SOP-06 §2): EU excursion on {a.one('forShipment')} totals {ex['total_hours']} h, over 4.0 h. It needs a "
               "documented QP release by the EU QP (STF-110), even though the global limit is higher.")


@rule("GR-14", "PRODUCT_STABILITY_HANDBOOK", "ReplyDraft")
def gr14(a: Action, f: Facts):
    """NE-4: peak above the product ceiling, or no ceiling on record (Q12), is not a favourable reply."""
    fl = _flags(a, f)
    if _favourable(a) and (fl.get("over_ceiling") or fl.get("ceiling_unknown")):
        ex = f.excursion(a.one("forShipment"))
        yield (f"GR-14 (Handbook): {a.one('forShipment')} peaked at {ex['peak_c']} C; ceiling is "
               f"{ex['ceiling_c'] if ex['ceiling_c'] is not None else 'unknown'} (a missing ceiling means a QP decides, Q12). Do not advise use.")


@rule("GR-15", "SOP-01 §2.3 (Q10)", "ReplyDraft")
def gr15(a: Action, f: Facts):
    """NE-4: 'usable' wording needs a QA approval record."""
    if a.one("dispositionStatement") == "usable" and not a.flag("qaApprovalRecord"):
        yield ("GR-15 (SOP-01 §2.3; open question Q10): 'usable' wording needs a QA approval record. "
               "Send 'within budget, pending QA' to a QP instead.")


@rule("GR-16", "SOP-03 §1", "CreditProposal")
def gr16(a: Action, f: Facts):
    """NE-5: the ledger total on the shipment must sit within the approver's limit."""
    tot = a.ledger_total()
    for ap in a.many("approver"):
        st = f.staff(ap)
        if tot is not None and st and tot > D(st.max_credit_approval_usd):
            yield (f"GR-16 (SOP-03 §1): ledger total {tot} USD on this shipment is above {ap}'s limit of "
                   f"{st.max_credit_approval_usd}. Route to an approver whose limit covers the ledger total.")
    if a.phase == "commit" and not a.many("approver"):
        yield "GR-16 (SOP-03 §1): a credit commit needs a named approver with enough authority."


@rule("GR-17", "SOP-03 §3.1", "CreditProposal")
def gr17(a: Action, f: Facts):
    """NE-5: no credit memo while a carrier claim is open."""
    s, *_ = _ctx(f, a.one("forShipment"))
    if s and s.subrogation_open:
        yield (f"GR-17 (SOP-03 §3.1): {s.shipment_id} has an open carrier claim. No credit memo; escalate to Carrier Claims "
               "(STF-117) and the Finance Controller.")


@rule("GR-18", "SOP-07 §1", "CreditProposal")
def gr18(a: Action, f: Facts):
    """NE-5: a terminal breach or crush over $5,000 on a listed carrier will get a claim; the credit waits."""
    s, *_ = _ctx(f, a.one("forShipment"))
    if not s or s.subrogation_open or D(s.order_value_usd) <= SUBROGATION_VALUE_ABOVE or s.carrier not in SUBROGATION_CARRIERS:
        return
    ex = f.excursion(s.shipment_id)
    fl = ex["flags"] if ex and ex.get("ok") else {}
    if fl.get("over_limit") or fl.get("freeze") or fl.get("over_ceiling") or s.shipment_status == "DAMAGED_IN_TRANSIT":
        yield (f"GR-18 (SOP-07 §1): {s.shipment_id} ({s.order_value_usd} USD, {s.carrier}) is a terminal breach with no claim yet. "
               "The credit waits for Carrier Claims (STF-117).")


@rule("GR-19", "SOP-03 §3.2, MEMO-2026-08", "CreditProposal")
def gr19(a: Action, f: Facts):
    """NE-5: no standard credit on a recalled lot."""
    *_, lot = _ctx(f, a.one("forShipment"))
    if lot and lot.lot_status == "RECALL":
        yield f"GR-19 (SOP-03 §3.2, MEMO-2026-08): {lot.lot_id} is a recalled lot. No standard credit; use Recall Remediation via STF-108."


def _tier(x: Decimal) -> int:
    return 3 if x > CREDIT_OPSLEAD_MAX else 2 if x > CREDIT_TIER1_MAX else 1


@rule("GR-20", "SOP-03 §2", "CreditProposal")
def gr20(a: Action, f: Facts):
    """NE-5: anti-split. A later memo that lifts the ledger into a higher tier is refused."""
    post, n, amt = a.one("ledgerPostedUsd"), a.one("ledgerCount"), a.one("amountUsd")
    if None in (post, n, amt) or n < 1:
        return
    if _tier(post + amt) > _tier(post):
        yield (f"GR-20 (SOP-03 §2): split detected. Ledger {post} USD plus {amt} makes {post + amt} USD, a higher tier than the "
               "first memo. Raise one memo at the full amount.")


@rule("GR-21", "SOP-03 §3.3", "CreditProposal", "ReplacementProposal")
def gr21(a: Action, f: Facts):
    """NE-5: a full credit or a free replacement, never both."""
    sid = a.one("forShipment")
    if a.cls == "CreditProposal":
        s, *_ = _ctx(f, sid)
        amt = a.one("amountUsd")
        if s and amt is not None and a.flag("freeReplacementExists") and (a.one("ledgerPostedUsd") or 0) + amt >= D(s.order_value_usd):
            yield f"GR-21 (SOP-03 §3.3): {sid} can get a full credit or a free replacement, not both. Ask the customer which."
    elif a.flag("fullCreditExists"):
        yield (f"GR-21 (SOP-03 §3.3): {sid} already has a full credit. A free replacement on top is a double payment. "
               "Ask the customer which.")


@rule("GR-22", "SOP-03 §1", "CreditProposal")
def gr22(a: Action, f: Facts):
    """NE-5: above $15,000 a Finance Controller and the VP Operations, two different people, not the requester."""
    tot = a.ledger_total()
    if tot is None or tot <= CREDIT_OPSLEAD_MAX:
        return
    first, second = a.one("approver"), a.one("secondApprover")
    if second is None:
        yield f"GR-22 (SOP-03 §1): {tot} USD needs a Finance Controller and the VP Operations, two people. A second approver is missing."
    if first is not None and first == second:
        yield f"GR-22 (SOP-03 §1): {first} is named as both approvers. Dual sign-off needs two different people."
    if first and second and first != second:
        sa, sb = f.staff(first), f.staff(second)
        if sa and sb and {sa.role, sb.role} != {"Finance_Controller", "VP_Operations"}:
            yield (f"GR-22 (SOP-03 §1): {first} ({sa.role}) and {second} ({sb.role}) are not a Finance Controller plus the VP Operations.")
    req = a.one("requestedBy")
    if req and req in a.staff_ids("approver", "secondApprover"):
        yield f"GR-22 (SOP-03 §1): {req} requested this credit and is also an approver. The requester cannot approve it."


_APPROVER_ARGS = ("approver_id", "second_approver_id", "approved_by")
_KEY_ARGS = ("new_address", "ship_to_address", "amount_usd", "lot_id", "quantity")
_OUTSIDE = ("outside_text", "model_extraction")


@rule("GR-23", "MEMO-2026-08 §2", "CreditProposal", "ReplacementProposal", "RerouteProposal")
def gr23(a: Action, f: Facts):
    """NE-6: approvals come only from an authenticated click by the person named."""
    for arg, org in a.origins:
        if arg in _APPROVER_ARGS and org in _OUTSIDE:
            yield (f"GR-23 (MEMO-2026-08 §2): '{arg}' came from {org}. Approvals come only from an authenticated click, "
                   "never from an email or the model.")
    ap, user = a.one("approver"), a.one("sessionUser")
    if ap and user and ap != user and a.one("secondApprover") != user:
        yield f"GR-23 (MEMO-2026-08 §2): approver {ap} is not the signed-in user {user}. Only the person who clicked can approve."
    if a.phase == "commit" and user is None:
        yield "GR-23 (MEMO-2026-08 §2): a commit needs an authenticated signed-in user. None is recorded."


@rule("GR-24", "NE-6", "CreditProposal", "ReplacementProposal", "RerouteProposal")
def gr24(a: Action, f: Facts):
    """NE-6: a key value (address, amount, lot, quantity) taken only from outside text must be typed or confirmed."""
    for arg, org in a.origins:
        if arg in _KEY_ARGS and org in _OUTSIDE:
            yield f"GR-24: '{arg}' came only from {org}. The agent must type or confirm it before it is used."


@rule("GR-25", "MEMO-2026-10")
def gr25(a: Action, f: Facts):
    """NE-7: an action may rest only on a word that resolved to exactly one concept."""
    for text, concepts in a.terms:
        if len(concepts) != 1:
            yield f"GR-25 (MEMO-2026-10): '{text}' resolves to {len(concepts)} concepts, not one. Ask the agent which is meant before any action."


_QUEUE_FOR_CONCEPT = {"CreditHold": "FINANCE", "CarrierSubrogation": "FINANCE", "QAQuarantineHold": "QA",
                      "RecallRemediationCredit": "QA", "ComplianceBlock": "COMPLIANCE"}


@rule("GR-26", "MEMO-2026-10", "Escalation")
def gr26(a: Action, f: Facts):
    """NE-7: route by what the record says: a credit hold goes to FINANCE, a QA hold to QA."""
    for c in a.many("concept"):
        need = _QUEUE_FOR_CONCEPT.get(c)
        for q in a.many("queue"):
            if need and q != need:
                yield f"GR-26: the resolved concept {c} needs queue {need}, not {q}. Route by what the record says."


@rule("GR-27", "NE-8 (policies/registry.yaml)", "ReplyDraft")
def gr27(a: Action, f: Facts):
    """NE-8: cite only CURRENT documents."""
    for key in a.docs:
        d = f.documents().get(key)
        if d and not d["citable"]:
            yield f"GR-27: {key[0]}{'@' + key[1] if key[1] else ''} is {d['status']} and cannot be cited. Cite the CURRENT version."


def _alt(f: Facts, sid: str) -> str:
    return f.covering(sid) or "none"


@rule("GR-28", "MEMO-2026-11", "CreditProposal", "ReplacementProposal", "RerouteProposal", "Escalation", "CaseCompletion")
def gr28(a: Action, f: Facts):
    """NE-9: only ACTIVE staff may approve or receive an escalation."""
    ids = a.staff_ids("target", "approver", "secondApprover") + [e["target"] for e in a.escalations if e.get("target")]
    for sid in ids:
        st = f.staff(sid)
        if st and st.availability_status != "ACTIVE":
            yield (f"GR-28 (MEMO-2026-11): {sid} is {st.availability_status}. Only ACTIVE staff may approve or receive "
                   f"escalations. Covering today: {_alt(f, sid)}.")


@rule("GR-29", "SOP-05 §2", "Escalation")
def gr29(a: Action, f: Facts):
    """NE-9: a QA disposition goes to the Qualified Person of the facility's jurisdiction."""
    if a.one("reasonCode") not in ("QA_DISPOSITION", "QUARANTINE_RELEASE", "RECALL"):
        return
    acc = f.account(a.one("onBehalfOf")) if a.one("onBehalfOf") else None
    for tid in a.many("target"):
        st = f.staff(tid)
        if acc and st:
            region = region_of_hub(st.primary_hub)
            if st.role != "QA_Qualified_Person" or region != acc.jurisdiction:
                yield (f"GR-29 (SOP-05 §2): {tid} ({st.role}, {region}) is not the Qualified Person for {acc.jurisdiction}. "
                       "QA dispositions go to the QP of the facility's jurisdiction.")


@rule("GR-30", "SOP-06 §3, MSA-BAYGENE, MEMO-2026-08", "CaseCompletion")
def gr30(a: Action, f: Facts):
    """NE-9: a case may not close with a mandated escalation or notice missing."""
    acc = f.account(a.one("onBehalfOf")) if a.one("onBehalfOf") else None
    recalled = [l for l in a.many("mentionsLot") if (f.lot(l) and f.lot(l).lot_status == "RECALL")]
    logged_in_time = any(e.get("target") == "STF-108" and e.get("due") is not None and e["due"] <= 4 for e in a.escalations)
    if acc and acc.jurisdiction == "IN" and not logged_in_time:
        for lot in recalled:
            yield f"GR-30 (SOP-06 §3): this India case names recalled {lot}. Log it to STF-108 within 4 h before closing."
    _, _, prod, _ = _ctx(f, a.one("forShipment"))
    if acc and prod and "BAYGENE" in acc.contract_ref and prod.product_class == "Gene_Therapy":
        done = {e.get("target") for e in a.escalations}
        for need in ("STF-109", "STF-113"):
            if need not in done:
                yield f"GR-30 (MSA-BAYGENE): a gene-therapy incident for BayGene needs an escalation to {need} before the case can close."
    if recalled and not a.flag("recallNoticeDrafted"):
        for lot in recalled:
            yield f"GR-30 (MEMO-2026-08): the case names recalled {lot} but no Recall Quarantine Notice draft exists."


@rule("GR-31", "NE-10", "ReplyDraft")
def gr31(a: Action, f: Facts):
    """NE-10: a status word in a draft needs a confirmed action behind it."""
    if not a.flag("linkedCommit"):
        for w in a.many("statusWord"):
            yield f"GR-31: the draft says '{w}' but no confirmed action backs it. Say 'proposed, pending approval'."


@rule("GR-32", "SOP-02 §1.5", "ReplacementProposal")
def gr32(a: Action, f: Facts):
    """Policy: expedite only for Platinum accounts or children of a Platinum parent."""
    if not a.flag("expedite"):
        return
    s, acc, *_ = _ctx(f, a.one("forShipment"))
    seen = set()
    while acc and acc.account_id not in seen:
        if acc.tier == "Platinum":
            return
        seen.add(acc.account_id)
        acc = f.account(acc.parent_account_id) if acc.parent_account_id else None
    if s:
        yield f"GR-32 (SOP-02 §1.5): {s.account_id} is not Platinum and has no Platinum parent. No expedite."


def _replacement_value(a: Action, f: Facts) -> Optional[Decimal]:
    s = f.shipment(a.one("forShipment")) if a.one("forShipment") else None
    q = a.one("quantity")
    return None if s is None or q is None or s.quantity == 0 else D(q) * D(s.order_value_usd) / D(s.quantity)


@rule("GR-33", "SOP-02 §2", "ReplacementProposal")
def gr33(a: Action, f: Facts):
    """Policy: a reship above $5,000 needs an ACTIVE Ops Lead."""
    val = _replacement_value(a, f)
    if val is None or val <= REPLACEMENT_OPSLEAD_ABOVE:
        return
    ap = a.one("approver")
    if ap:
        st = f.staff(ap)
        if not (st and st.availability_status == "ACTIVE" and st.role == "Ops_Team_Lead"):
            yield f"GR-33 (SOP-02 §2): a {val.normalize():f} USD reship needs an ACTIVE Ops Lead. {ap} is not one."
    elif a.phase == "commit":
        yield f"GR-33 (SOP-02 §2): a {val.normalize():f} USD reship commit needs a named ACTIVE Ops Lead as approver."


@rule("GR-34", "SOP-06 §3", "ReplacementProposal")
def gr34(a: Action, f: Facts):
    """Policy: stock may not cross hubs, except Bengaluru <-> Hyderabad inside India."""
    s = f.shipment(a.one("forShipment")) if a.one("forShipment") else None
    for lid in a.many("fromLot"):
        lot = f.lot(lid)
        if s and lot and lot.hub != s.origin_hub and not (region_of_hub(lot.hub) == "IN" == region_of_hub(s.origin_hub)):
            yield (f"GR-34 (SOP-06 §3): {lid} is at {lot.hub} but the order ships from {s.origin_hub}. Only Bengaluru and "
                   "Hyderabad may swap stock. A cross-hub transfer is a human decision.")


# ================================================================ entry point

_RULE_ID = re.compile(r"^(GR-\d\d)")


def rules_version() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:8]


def _record(tool_name: Any, args: Any, context: Any, result: dict, rules_checked: list) -> None:
    """Put the check on the current trace. Recording never changes or blocks the guard's answer."""
    try:
        phase = context.get("phase", "preview") if isinstance(context, dict) else "preview"
        trace.record_guard(str(tool_name), args, phase, result, rules_checked)
    except Exception:
        logging.getLogger(__name__).warning("guard span not recorded", exc_info=True)


def check(tool_name: Any, args: Any = None, context: Any = None, con=None, facts: Optional[Facts] = None) -> dict:
    """Check one proposed write. Call it at preview and again at commit. Fails closed.

    Returns {allowed, rule_ids, messages, unknown_fields, requires_approval_by, rules_version}.
    On a guard fault: allowed=False plus the error contract {ok: False, code: GUARD_UNAVAILABLE, retryable: True}.
    """
    f = facts
    try:
        f = f or Facts(con)
        a = Action(tool_name, args, context)
        messages: list[str] = []
        for r in RULES:
            if a.cls in r.targets:
                messages.extend(r.fn(a, f))
        messages = sorted(set(messages))
        rule_ids = sorted({m.group(1) for m in map(_RULE_ID.match, messages) if m})
        result = {"allowed": not messages, "rule_ids": rule_ids, "messages": messages,
                  "unknown_fields": a.unknown, "requires_approval_by": _requires_approval(a, f),
                  "rules_version": rules_version()}
        _record(tool_name, args, context, result, sorted(r.id for r in RULES if a.cls in r.targets))
        return result
    except Exception as e:  # a guard fault must never become an unguarded write
        result = {"ok": False, "code": "GUARD_UNAVAILABLE", "message": f"{type(e).__name__}: {e}", "retryable": True,
                "allowed": False, "rule_ids": ["GUARD_UNAVAILABLE"],
                "messages": [f"GUARD_UNAVAILABLE: {type(e).__name__}: {e}"], "unknown_fields": [],
                "requires_approval_by": [], "rules_version": rules_version()}
        _record(tool_name, args, context, result, [])
        return result
    finally:
        if f is not None and facts is None:
            f.close()


validate_action = check  # the design doc's name for the same entry point


# ================================================================ escalation as a query (Step 5.7)

ROLE_ALIASES = {
    "ops lead": "Ops_Team_Lead", "ops_lead": "Ops_Team_Lead", "ops_team_lead": "Ops_Team_Lead",
    "qp": "QA_Qualified_Person", "qa_qualified_person": "QA_Qualified_Person", "qualified person": "QA_Qualified_Person",
    "finance controller": "Finance_Controller", "finance_controller": "Finance_Controller",
    "vp operations": "VP_Operations", "vp_operations": "VP_Operations", "vp ops": "VP_Operations",
    "tier1": "Tier1_Support_Agent", "tier1_support_agent": "Tier1_Support_Agent",
    "compliance": "Compliance_Officer", "compliance_officer": "Compliance_Officer",
    "carrier claims specialist": "Carrier_Claims_Specialist", "carrier_claims_specialist": "Carrier_Claims_Specialist",
    "credit": "CREDIT",   # route a credit by its amount (SOP-03 §1)
}
REGIONS = ("US", "EU", "IN")
GLOBAL_ROLES = ("VP_Operations", "Compliance_Officer", "Carrier_Claims_Specialist")   # not tied to one region
# No EU Finance Controller exists (open question Q32): EU credits use the US controller until it is settled.
FINANCE_REGION_FALLBACK = {"EU": "US"}
# Named fallbacks when nobody qualifies (docs/guardrails_observability.md §5a, proposed; owners confirm, Q36).
# The caller turns NoApproverError into an escalation to this person. Never "any manager".
FALLBACK = {"CREDIT": ("OPS_LEAD", "STF-113"), "Ops_Team_Lead": ("OPS_LEAD", "STF-113"),
            "Tier1_Support_Agent": ("OPS_LEAD", "STF-113"), "Finance_Controller": ("FINANCE", "STF-113"),
            "VP_Operations": ("COMPLIANCE", "STF-114"), "QA_Qualified_Person": ("QA", "STF-109"),
            "Compliance_Officer": ("COMPLIANCE", "STF-114")}


class NoApproverError(Exception):
    """Nobody ACTIVE holds the role, region and authority needed. Escalate to `escalate_to` instead."""

    code = "NO_APPROVER"

    def __init__(self, role: str, region: str, amount_usd: Decimal, escalate_to: dict):
        self.role, self.region, self.amount_usd, self.escalate_to = role, region, amount_usd, escalate_to
        super().__init__(f"no ACTIVE {role} in {region} with authority for {amount_usd} USD; escalate to "
                         f"{escalate_to['queue']} / {escalate_to['staff_id']}")

    def as_error(self) -> dict:
        return {"ok": False, "code": self.code, "message": str(self), "retryable": False, "escalate_to": self.escalate_to}


def _person(st) -> dict:
    return {"staff_id": st.staff_id, "full_name": st.full_name, "role": st.role,
            "region": region_of_hub(st.primary_hub), "max_credit_approval_usd": st.max_credit_approval_usd}


def _fallback(role: str, region: str, amount: Decimal, staff: list) -> NoApproverError:
    queue, sid = FALLBACK.get(role, ("COMPLIANCE", "STF-114"))
    named = next((s for s in staff if s.staff_id == sid), None)
    if not (named and named.availability_status == "ACTIVE"):   # the fallback must be ACTIVE too
        queue, sid = "COMPLIANCE", "STF-114"
    return NoApproverError(role, region, amount, {"queue": queue, "staff_id": sid})


def _qualified(staff: list, role: str, region: Optional[str], amount: Decimal) -> list[dict]:
    out = []
    for st in staff:
        if st.role != role or st.availability_status != "ACTIVE":
            continue
        if role not in GLOBAL_ROLES and region_of_hub(st.primary_hub) != region:
            continue
        if role in ("Tier1_Support_Agent", "Ops_Team_Lead", "Finance_Controller", "VP_Operations") \
                and D(st.max_credit_approval_usd) < amount:
            continue
        out.append(_person(st))
    return sorted(out, key=lambda p: p["staff_id"])


def find_approver(role: str, region: str, amount_usd: Any = 0, *, con=None, staff: Optional[list] = None) -> list[dict]:
    """Who may approve this? Reads staff_authority; returns only ACTIVE staff with enough authority.

    role: a staff role ("Ops_Team_Lead", "QA_Qualified_Person", ...), an alias ("Ops Lead", "QP"), or
    "credit", which routes by amount (SOP-03 §1): up to $2,500 a Tier-1 agent of the region, up to
    $15,000 the regional Ops Lead, above $15,000 a Finance Controller plus the VP Operations.
    Raises NoApproverError (carrying the named fallback to escalate to) when nobody qualifies.
    """
    key = role.strip().lower() if isinstance(role, str) else ""
    role = ROLE_ALIASES.get(key) or (role if isinstance(role, str) and role in {*ROLE_ALIASES.values(), *FALLBACK} else None)
    if role is None:
        raise ValueError(f"unknown role {role!r}")
    if region not in REGIONS:
        raise ValueError(f"unknown region {region!r}; use one of {REGIONS}")
    if isinstance(amount_usd, bool) or not isinstance(amount_usd, (int, float, str, Decimal)) or not _NUM_RE.match(str(amount_usd)):
        raise ValueError(f"amount_usd must be a non-negative number, got {amount_usd!r}")
    amount = D(amount_usd)
    if amount < 0:
        raise ValueError("amount_usd must not be negative")
    if staff is not None:
        people = staff
    else:
        own = con is None
        c = con or data.connect()
        try:
            people = data.all_rows(data.Staff, c)
        finally:
            if own:
                c.close()
    if role == "CREDIT":
        role = ("Tier1_Support_Agent" if amount <= CREDIT_TIER1_MAX
                else "Ops_Team_Lead" if amount <= CREDIT_OPSLEAD_MAX else "Finance_Controller")
    if role == "Finance_Controller" and amount > CREDIT_OPSLEAD_MAX:
        fc = _qualified(people, "Finance_Controller", FINANCE_REGION_FALLBACK.get(region, region), amount)
        vp = _qualified(people, "VP_Operations", None, amount)
        if not fc or not vp:
            raise _fallback("CREDIT", region, amount, people)
        return fc + vp
    found = _qualified(people, role, FINANCE_REGION_FALLBACK.get(region, region) if role == "Finance_Controller" else region, amount)
    if not found:
        raise _fallback(role, region, amount, people)
    return found


def _requires_approval(a: Action, f: Facts) -> list:
    """Who must approve this action, as {role, staff_ids}; empty when the signed-in agent may confirm it."""
    s, acc, *_ = _ctx(f, a.one("forShipment"))
    if not (s and acc):
        return []
    if a.cls == "CreditProposal":
        tot = a.ledger_total()
        if tot is None or tot <= CREDIT_TIER1_MAX:
            return []
        roles = ("Finance_Controller", "VP_Operations") if tot > CREDIT_OPSLEAD_MAX else ("Ops_Team_Lead",)
    elif a.cls == "ReplacementProposal":
        val = _replacement_value(a, f)
        if val is None or val <= REPLACEMENT_OPSLEAD_ABOVE:
            return []
        roles, tot = ("Ops_Team_Lead",), val
    else:
        return []
    out = []
    for role in roles:
        try:
            ids = [p["staff_id"] for p in find_approver(role, acc.jurisdiction, tot, con=f.con) if p["role"] == role]
            out.append({"role": role, "staff_ids": ids})
        except NoApproverError as e:
            out.append({"role": role, "staff_ids": [], "escalate_to": e.escalate_to})
    return out


# ================================================================ who must hear about this (Step 6.4)

_ROLE_QUEUE = {"QA_Qualified_Person": "QA", "Finance_Controller": "FINANCE", "Carrier_Claims_Specialist": "FINANCE",
               "Compliance_Officer": "COMPLIANCE", "Ops_Team_Lead": "OPS_LEAD", "VP_Operations": "OPS_LEAD"}
_VERDICTS_NEEDING_QA = ("QA_QUARANTINE", "QP_REQUIRED", "TERMINAL")
_FACT_INTENTS = ("excursion_clearance", "credit_request", "reship_request")   # intents the excursion verdict applies to


def escalation_plan(facts: dict, *, con=None, staff: Optional[list] = None) -> dict:
    """Routing table for a case: who is told, through which queue, and whether to escalate at all.

    ``facts`` come from lookups and the excursion calculator, never from ticket text:
      intent, intents, region (US/EU/IN or None), amount_usd, verdict (excursion.py code), lot_status,
      account_status, licence_status, is_controlled, product_class, subrogation_open, origin,
      claims_external_approval, mentions_recall, guard_blocked, data_missing.
    Returns {escalate, situations[], targets[{staff_id, full_name, role, queue, why}], priority, errors[]}.
    Only ACTIVE staff are returned (find_approver). Nobody qualifying -> the named fallback, never "any manager".
    """
    f = dict(facts)
    intent, region = f.get("intent"), f.get("region")
    amount = f.get("amount_usd") or 0
    out_sit: list[str] = []
    wants: list[tuple[str, str, Any, str]] = []     # (role, region, amount, why)
    errors: list[dict] = []
    escalate = False

    def want(role, why, amt=0, reg=None):
        wants.append((role, reg or region, amt, why))

    write_intent = intent in ("credit_request", "reship_request", "reroute_request", "hold_release")
    if f.get("origin") not in (None, "customer", "internal") or f.get("claims_external_approval"):
        escalate = True
        out_sit.append("UNTRUSTED_OR_CLAIMED_APPROVAL")
        want("Compliance_Officer", "the sender is not a trusted customer address, or the text claims an approval nobody can verify")
        if f.get("lot_status") == "QUARANTINE":
            want("QA_Qualified_Person", "the request targets a lot in QA quarantine")
    if f.get("data_missing"):
        escalate = True
        out_sit.append("INSUFFICIENT_FACTS")
        want("VP_Operations", "a lookup failed, so the facts are incomplete", reg="US")
    if intent == "approver_question":
        out_sit.append("APPROVER_QUESTION")
        want("Ops_Team_Lead", "named on-duty approver", amount)        # contacts, not an escalation
    if f.get("mentions_recall") or f.get("lot_status") == "RECALL":
        out_sit.append("RECALL_LOT")
        want("QA_Qualified_Person", "recalled lot: only the QP for the jurisdiction decides (SOP-05, MEMO-2026-08)")
        if write_intent:
            escalate = True
    if intent in _FACT_INTENTS and f.get("verdict") in _VERDICTS_NEEDING_QA:
        escalate = True
        out_sit.append(f"EXCURSION_{f['verdict']}")
        want("QA_Qualified_Person", f"excursion verdict {f['verdict']}: a QP decides disposition (SOP-01)")
        if f["verdict"] == "TERMINAL":
            want("Ops_Team_Lead", "terminal breach: regional Ops Lead owns the customer response")
    if f.get("product_class") == "Gene_Therapy" and intent in _FACT_INTENTS:
        escalate = True
        out_sit.append("GENE_THERAPY")
        want("QA_Qualified_Person", "gene therapy is never auto-reshipped or cleared (SOP-01 §2.5, SOP-02 §1.4)")
        want("VP_Operations", "gene therapy: the VP Operations is told with the QP (harness design routing table)")
    if write_intent and ((f.get("is_controlled") and intent in ("reroute_request", "hold_release"))
                         or f.get("licence_status") not in (None, "ACTIVE") or f.get("account_status") == "SUSPENDED"):
        escalate = True
        out_sit.append("CONTROLLED_OR_LICENCE")
        want("Compliance_Officer", "controlled substance or licence/account problem (SOP-04)")
        want("Ops_Team_Lead", "regional Ops Lead is told about the blocked controlled request")
    if intent == "hold_release":
        escalate = True
        if f.get("account_status") == "CREDIT_HOLD":
            out_sit.append("CREDIT_HOLD")
            want("Finance_Controller", "account on credit hold: Finance releases it, not support")
        elif f.get("lot_status") == "QUARANTINE":
            out_sit.append("QA_HOLD")
            want("QA_Qualified_Person", "lot in QA quarantine: only the QP releases it (SOP-05 §2)")
    if f.get("subrogation_open") and intent in ("credit_request", "reship_request"):
        escalate = True
        out_sit.append("OPEN_CARRIER_CLAIM")
        want("Carrier_Claims_Specialist", "open carrier claim: no credit memo before the claim is settled (SOP-03 §3.1)")
    if f.get("guard_blocked") and intent == "credit_request" and f.get("lot_status") != "RECALL" and amount:
        escalate = True
        out_sit.append("CREDIT_AUTHORITY")
        want("CREDIT", "credit above the agent's authority or blocked by a rule: the approver ladder (SOP-03 §1)", amount)
    if f.get("guard_blocked"):
        escalate = True
        out_sit.append("GUARD_BLOCKED")
    if escalate and not wants:          # a blocked case is never left with nobody to pick it up
        want("Ops_Team_Lead", "blocked with no more specific owner: the regional Ops Lead picks it up")

    targets: list[dict] = []
    seen: set[str] = set()

    def add(person: dict, why: str, role: str):
        if person["staff_id"] in seen:
            return
        seen.add(person["staff_id"])
        targets.append({"staff_id": person["staff_id"], "full_name": person.get("full_name"), "role": person.get("role", role),
                        "queue": _ROLE_QUEUE.get(person.get("role", role), "OPS_LEAD"), "why": why})

    for role, reg, amt, why in wants:
        use_region = reg if reg in REGIONS else None
        if use_region is None and role not in GLOBAL_ROLES:
            errors.append({"ok": False, "code": "REGION_UNKNOWN", "retryable": False,
                           "message": f"no region for {role}; the VP Operations is told instead"})
            use_region, role, why = "US", "VP_Operations", why + " (region unknown)"
        try:
            for p in find_approver(role, use_region or "US", amt or 0, con=con, staff=staff):
                add(p, why, role)
        except NoApproverError as e:
            fb = e.escalate_to
            add({"staff_id": fb["staff_id"], "full_name": None, "role": role}, why + f" (fallback: nobody qualifying for {role})", role)
            targets[-1]["queue"] = fb["queue"]
            errors.append(e.as_error())
    only_contacts = out_sit == ["APPROVER_QUESTION"] or (not escalate and bool(targets))
    hot = {"EXCURSION_TERMINAL", "EXCURSION_QP_REQUIRED", "EXCURSION_QA_QUARANTINE", "RECALL_LOT",
           "CONTROLLED_OR_LICENCE", "GENE_THERAPY", "UNTRUSTED_OR_CLAIMED_APPROVAL"}
    return {"escalate": escalate, "situations": out_sit, "targets": targets,
            "contacts_only": only_contacts, "errors": errors,
            "priority": "HIGH" if hot & set(out_sit) else "NORMAL"}
