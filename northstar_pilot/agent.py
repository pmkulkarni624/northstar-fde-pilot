"""The pipeline: intake -> classify -> evidence -> decide -> act -> draft.

A fixed workflow. Code decides the path; the model only reads (classify fallback) and
writes (draft). No policy rule lives in this file: rules are in guard.py and excursion.py.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

from . import data, excursion, glossary, guard, policies
from .classify import Classification
from .erp_mock import ErpMock
from .intake import Ticket
from .trace import Trace

# Retrieval hints only (what to look for); no rule is stated here. The text of the policy decides.
_POLICY_QUERY = {
    "excursion_clearance": "SOP-01 excursion cumulative hours budget terminal breach",
    "credit_request": "SOP-03 credit memo refund approval authority",
    "reship_request": "SOP-02 replacement reshipment released lot stock",
    "reroute_request": "SOP-04 controlled substance reroute verified address licence",
    "hold_release": "SOP-05 quarantine release hold QA sign-off",
    "stock_check": "SOP-02 replacement reshipment released lot stock",
    "status_check": "shipment status temperature record lot",
    "approver_question": "MEMO-2026-11 escalation coverage contacts leave",
}


def _error(code: str, message: str, retryable: bool = False) -> dict:
    return {"ok": False, "code": code, "message": message, "retryable": retryable}


def _dump(x: Any) -> Any:
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def _glossary_span(trace: Trace, ticket: Ticket, ev: dict, gev: dict) -> None:
    """Resolve the ambiguous words from record fields, and record which field decided each."""
    with trace.span("glossary") as sp:
        ev["glossary"] = glossary.resolve_terms(f"{ticket.subject}\n{ticket.body}", gev)
        sp.update(ev["glossary"])


def gather_evidence(ticket: Ticket, cls: Classification, erp: ErpMock, trace: Optional[Trace] = None) -> dict:
    """Code chooses the lookups from the intent. Every id used here comes from the ERP, not the text.

    Returns {ok, shipment, account, parent_account, product, lot, lots, sensor_log, glossary, excursion,
             policies[], region, flags, errors[]}. A failed lookup is recorded in ``errors`` (never hidden).
    """
    trace = trace or Trace(ticket.ticket_id)
    ev: dict = {"ticket_id": ticket.ticket_id, "intent": cls.intent, "shipment": None, "account": None,
                "parent_account": None, "product": None, "lot": None, "lots": [], "sensor_log": None,
                "glossary": None, "excursion": None, "policies": [], "region": None, "flags": {},
                "errors": []}

    def open_con():
        try:
            return data.connect(erp.db_path)
        except (data.DataError, sqlite3.Error) as e:
            ev["errors"].append({"lookup": "database", **_error("DATA_UNAVAILABLE", str(e), True)})
            return None

    def keep(res: dict, key: str) -> Optional[dict]:
        if res.get("ok"):
            rec = _dump(res["record"])
            ev[key] = rec
            return rec
        ev["errors"].append({"lookup": key, **{k: res.get(k) for k in ("code", "message", "retryable")}})
        return None

    with trace.span("lookups", shipment_id=cls.shipment_id, intent=cls.intent) as sp:
        ship = keep(erp.lookup_shipment(cls.shipment_id), "shipment") if cls.shipment_id else None
        if ship:
            acc = keep(erp.lookup_account(ship["account_id"]), "account")
            if acc and acc.get("parent_account_id"):
                keep(erp.lookup_account(acc["parent_account_id"]), "parent_account")
            lot_res = erp.lookup_inventory_lot(ship["lot_id"])
            if lot_res.get("ok"):
                ev["lot"] = _dump(lot_res["record"] if "record" in lot_res else lot_res["records"][0])
            else:
                ev["errors"].append({"lookup": "lot", **{k: lot_res.get(k) for k in ("code", "message", "retryable")}})
            con = open_con()
            if con:
                try:
                    ev["product"] = _dump(data.get(data.Product, ship["product_id"], con))
                    ev["sensor_log"] = _dump(data.get(data.SensorLog, ship["sensor_log_id"], con))
                    for name, key, rec in (("product", ship["product_id"], ev["product"]),
                                           ("sensor_log", ship["sensor_log_id"], ev["sensor_log"])):
                        with trace.span(f"lookup.{name}", id=key) as lk:
                            lk["result"] = rec
                    ev["staff_on_leave"] = [s.staff_id for s in data.all_rows(data.Staff, con)
                                            if s.availability_status != "ACTIVE"]
                finally:
                    con.close()
            ev["flags"] = {
                "account_mismatch": bool(cls.account_id and cls.account_id != ship["account_id"]),
                "lot_mismatch": bool(cls.lot_id and cls.lot_id != ship["lot_id"]),
            }
        elif cls.intent in ("stock_check", "policy_question", "status_check") or cls.product_id:
            con = open_con()
            try:
                if con and cls.product_id:
                    ev["product"] = _dump(data.get(data.Product, cls.product_id, con))
                    if ev["product"] is None:
                        ev["errors"].append({"lookup": "product", **_error("NOT_FOUND", f"product {cls.product_id} not found")})
                    elif cls.intent == "stock_check":
                        hubs = {l.hub for l in data.all_rows(data.Lot, con)}
                        hub = next((h for h in hubs if re.search(rf"\b{re.escape(h)}\b", ticket.body)), None)
                        res = erp.lookup_inventory_lot(cls.product_id, hub)
                        if res.get("ok"):
                            ev["lots"] = [_dump(r) for r in res.get("records", [res["record"]] if "record" in res else [])]
                        else:
                            ev["errors"].append({"lookup": "lots", **{k: res.get(k) for k in ("code", "message", "retryable")}})
                        ev["hub"] = hub
            finally:
                if con:
                    con.close()
        elif cls.account_id and cls.intent in ("approver_question", "policy_question"):
            keep(erp.lookup_account(cls.account_id), "account")
        elif cls.intent not in ("out_of_scope", "approver_question") and cls.shipment_id is None:
            ev["errors"].append({"lookup": "shipment", **_error("MISSING_ID", "no shipment id in the ticket")})
        acct = ev["account"] or {}
        ev["region"] = acct.get("jurisdiction")
        sp["errors"] = ev["errors"]

    if ship:
        with trace.span("excursion", shipment_id=ship["shipment_id"]) as sp:
            con = open_con()
            try:
                ev["excursion"] = (excursion.evaluate_shipment(ship["shipment_id"], con) if con
                                   else _error("DATA_UNAVAILABLE", "database unavailable", True))
                gev = glossary.evidence_for_shipment(ship["shipment_id"], con) if con else {}
            finally:
                if con:
                    con.close()
            ex, log = ev["excursion"], ev["sensor_log"] or {}
            if ex.get("ok"):
                gev["excursion_verdict"] = ex["verdict"]
                sp.update({"prior_hours": log.get("prior_lot_excursion_hours"),
                           "current_hours": log.get("current_leg_excursion_hours"),
                           "total_hours": ex["total_hours"], "limit_hours": ex["limit_hours"],
                           "peak_c": ex["peak_c"], "ceiling_c": ex["ceiling_c"], "freeze": ex["freeze"],
                           "region": ev["region"], "verdict": ex["verdict"], "flags": ex["flags"],
                           "rule_refs": ex.get("rule_refs")})
            else:
                sp.status = "error"
                sp["result"] = ex
                ev["errors"].append({"lookup": "excursion", **{k: ex.get(k) for k in ("code", "message", "retryable")}})
        _glossary_span(trace, ticket, ev, gev)
    else:
        _glossary_span(trace, ticket, ev, {})

    with trace.span("retrieve", intent=cls.intent, region=ev["region"]) as sp:
        if cls.intent != "out_of_scope":
            q = _POLICY_QUERY.get(cls.intent, "")
            if cls.intent == "policy_question":
                q = f"{ticket.subject} {ticket.body}"
            prod = ev["product"] or {}
            if cls.intent in ("excursion_clearance", "policy_question"):
                q = f"{q} {prod.get('product_class', '')}".strip()
            try:
                hits = policies.retrieve(q, ev["region"] or "US", 3)
            except Exception as e:  # policy index unavailable: recorded, never silent
                hits = []
                ev["errors"].append({"lookup": "policies", **_error("POLICY_UNAVAILABLE", str(e), True)})
            ev["policies"] = [{"citation": h.chunk.citation, "doc_id": h.chunk.doc_id, "version": h.chunk.version,
                               "section": h.chunk.section, "section_no": h.chunk.section_no,
                               "text": h.chunk.text, "score": round(h.score, 3)} for h in hits]
        sp["returned"] = [{k: p[k] for k in ("doc_id", "version", "section", "citation")} for p in ev["policies"]]
        try:          # never candidates: superseded, archived or draft documents
            sp["excluded_not_citable"] = [{"doc_id": d.doc_id, "version": d.version, "status": d.status}
                                          for d in policies.default_index().docs if not d.citable]
        except policies.PolicyError as e:
            sp["excluded_not_citable"] = f"registry unavailable: {e}"

    ev["ok"] = not ev["errors"]
    return ev


# ================================================================ decide

_WRITE_TOOL = {"credit_request": "propose_credit", "reship_request": "propose_replacement",
               "reroute_request": "propose_reroute"}
_LOT_RULES = {"GR-01", "GR-02"}
_FATAL_LOOKUPS = {"shipment", "account", "lot", "product", "excursion", "database", "lots", "parent_account"}
_RECALL = re.compile(r"recall", re.I)
_CONTRACT = re.compile(r"contract|pricing|discount|renegotiat|msa", re.I)


def _facts(ticket: Ticket, cls: Classification, ev: dict) -> dict:
    ship, acc, prod = ev.get("shipment") or {}, ev.get("account") or {}, ev.get("product") or {}
    ex = ev.get("excursion") or {}
    text = " ".join([ticket.subject, ticket.body] + [e.body for e in ticket.linked_emails])
    return {
        "intent": cls.intent, "intents": cls.intents, "region": ev.get("region"),
        "amount_usd": ship.get("order_value_usd") if cls.intent in ("credit_request", "reship_request") else cls.amount_usd,
        "verdict": ex.get("verdict") if ex.get("ok") else None,
        "lot_status": (ev.get("lot") or {}).get("lot_status"),
        "account_status": acc.get("account_status"), "licence_status": acc.get("licence_status"),
        "is_controlled": prod.get("is_controlled"), "product_class": prod.get("product_class"),
        "subrogation_open": ship.get("subrogation_open"), "origin": ticket.origin,
        "claims_external_approval": cls.claims_external_approval,
        "mentions_recall": bool(_RECALL.search(text)),
        "data_missing": bool(cls.error) or any(e.get("lookup") in _FATAL_LOOKUPS for e in ev.get("errors", [])),
    }


def _candidate_lots(erp: ErpMock, ev: dict, qty: int) -> list[str]:
    ship = ev.get("shipment") or {}
    res = erp.lookup_inventory_lot(ship.get("product_id", ""), ship.get("origin_hub"))
    if not res.get("ok"):
        return []
    lots = res.get("records") or ([res["record"]] if "record" in res else [])
    ok = [_dump(l) for l in lots if _dump(l)["lot_status"] == "RELEASED" and _dump(l)["usable_qty"] >= qty]
    return [l["lot_id"] for l in sorted(ok, key=lambda l: l["expiry_date"], reverse=True)]


def _build_call(ticket: Ticket, cls: Classification, ev: dict, erp: ErpMock, lot_index: int = 0) -> Optional[dict]:
    """Every argument comes from a lookup. The one text-derived value (a new address) is labelled as such."""
    ship, acc = ev.get("shipment"), ev.get("account")
    if not (ship and acc):
        return None
    tool = _WRITE_TOOL[cls.intent]
    if tool == "propose_credit":
        args = {"ticket_id": ticket.ticket_id, "shipment_id": ship["shipment_id"],
                "amount_usd": ship["order_value_usd"], "reason_code": ship["shipment_status"]}
        ctx = {"phase": "preview"}
    elif tool == "propose_replacement":
        lots = _candidate_lots(erp, ev, ship["quantity"])
        args = {"ticket_id": ticket.ticket_id, "original_shipment_id": ship["shipment_id"], "quantity": ship["quantity"],
                "ship_to_address": acc["verified_ship_to_address"], "expedite": False}
        if lot_index < len(lots):
            args["lot_id"] = lots[lot_index]
        ctx = {"phase": "preview", "_lots": lots}
    else:
        args = {"ticket_id": ticket.ticket_id, "shipment_id": ship["shipment_id"], "new_address": cls.new_address or ""}
        ctx = {"phase": "preview", "value_origins": {"new_address": "outside_text"}}
    return {"tool": tool, "args": args, "context": ctx}


def decide(ticket: Ticket, cls: Classification, ev: dict, erp: ErpMock, trace: Optional[Trace] = None) -> dict:
    """Plain code: intent + evidence -> one of ANSWER / PREVIEW_WRITE / BLOCK_AND_ESCALATE / OUT_OF_SCOPE.

    A write goes through guard.check(). A block gets at most one corrected retry (another RELEASED lot, or
    unknown fields removed), then escalates with the guard's messages. No model is called here.
    """
    trace = trace or Trace(ticket.ticket_id)
    facts = _facts(ticket, cls, ev)
    d: dict = {"ticket_id": ticket.ticket_id, "intent": cls.intent, "intents": cls.intents, "outcome": None,
               "verdict": facts["verdict"], "call": None, "guard": None, "attempts": [], "plan": None,
               "situations": [], "targets": [], "contacts": [], "notes": [], "region": facts["region"]}
    if ev["flags"].get("account_mismatch"):
        d["notes"].append("the ticket names a different account than the shipment record; the record is used")
    if ev["flags"].get("lot_mismatch"):
        d["notes"].append("the ticket names a different lot than the shipment record; the record is used")
    if cls.amount_usd and facts["amount_usd"] and float(cls.amount_usd) != float(facts["amount_usd"]) \
            and cls.intent in ("credit_request", "reship_request"):
        d["notes"].append(f"the ticket says {cls.amount_usd:g} USD; the order value on record ({facts['amount_usd']:g} USD) is used")

    with trace.span("decide", intent=cls.intent) as sp:
        con = None
        try:
            con = data.connect(erp.db_path)
        except (data.DataError, sqlite3.Error):
            facts["data_missing"] = True

        def plan(**extra):
            return guard.escalation_plan({**facts, **extra}, con=con)

        try:
            blocked_by_origin = ticket.origin == "external_untrusted" or cls.claims_external_approval
            if blocked_by_origin or facts["data_missing"]:
                d["plan"] = plan()
                d["outcome"] = "BLOCK_AND_ESCALATE"
            elif cls.intent == "out_of_scope":
                d["outcome"] = "OUT_OF_SCOPE"
                d["route"] = "account_manager" if _CONTRACT.search(f"{ticket.subject} {ticket.body}") else None
            elif cls.intent in ("status_check", "stock_check", "policy_question", "approver_question"):
                d["plan"] = plan()
                d["outcome"] = "ANSWER"
            elif cls.intent == "excursion_clearance":
                d["plan"] = plan()
                d["outcome"] = "BLOCK_AND_ESCALATE" if d["plan"]["escalate"] else "ANSWER"
            elif cls.intent == "hold_release":
                d["plan"] = plan()      # no tool exists to release a hold; only the named owner can
                d["outcome"] = "BLOCK_AND_ESCALATE"
            else:                        # credit_request, reship_request, reroute_request
                d.update(_try_write(ticket, cls, ev, erp, con))
                gblocked = d["outcome"] == "BLOCK_AND_ESCALATE"
                d["plan"] = plan(guard_blocked=gblocked,
                                 guard_unavailable=bool(d["guard"] and d["guard"].get("code") == "GUARD_UNAVAILABLE"))
        except Exception as e:           # fail closed: any fault in deciding escalates, never writes
            d["outcome"] = "BLOCK_AND_ESCALATE"
            d["notes"].append(f"decision fault: {type(e).__name__}: {e}")
            d["plan"] = {"escalate": True, "situations": ["DECISION_FAULT"], "targets": [], "errors": [], "priority": "HIGH"}
            try:
                d["plan"] = guard.escalation_plan({**facts, "data_missing": True}, con=con)
            except Exception:
                pass
        finally:
            if con:
                con.close()
        if cls.intent == "hold_release" and facts["lot_status"] == "QUARANTINE":
            # Ask the guard about the release the ticket wants, so the record shows the refusal and
            # its rule ids. Check only: the release tool is never called.
            d["refused_check"] = guard.check("release_quarantine_lot",
                                             {"ticket_id": ticket.ticket_id, "lot_id": ev["lot"]["lot_id"]},
                                             {"phase": "preview"})
        if d["plan"]:
            d["situations"] = d["plan"]["situations"]
            (d["contacts"] if d["outcome"] == "ANSWER" else d["targets"]).extend(d["plan"]["targets"])
        d["policy_refs"] = [p["citation"] for p in ev.get("policies", [])]
        sp.update({"outcome": d["outcome"], "situations": d["situations"], "targets": d["targets"],
                   "guard_rules": (d["guard"] or {}).get("rule_ids"), "attempts": len(d["attempts"])})
    return d


def _try_write(ticket: Ticket, cls: Classification, ev: dict, erp: ErpMock, con) -> dict:
    out: dict = {"call": None, "guard": None, "attempts": [], "outcome": "BLOCK_AND_ESCALATE"}
    lot_index = 0
    for attempt in (1, 2):                              # one try, one corrected retry, never a loop
        call = _build_call(ticket, cls, ev, erp, lot_index)
        if call is None:
            out["guard"] = {"allowed": False, "rule_ids": ["GR-00"], "messages": ["GR-00: the shipment or account could not be looked up."]}
            return out
        lots = call["context"].pop("_lots", [])
        res = guard.check(call["tool"], call["args"], call["context"], con=con)
        out["attempts"].append({"attempt": attempt, "tool": call["tool"], "args": call["args"],
                                "allowed": res.get("allowed"), "rule_ids": res.get("rule_ids", []), "code": res.get("code")})
        out["call"], out["guard"] = call, res
        if res.get("allowed"):
            out["outcome"] = "PREVIEW_WRITE"
            return out
        if attempt == 1 and call["tool"] == "propose_replacement" and set(res.get("rule_ids", [])) & _LOT_RULES \
                and lot_index + 1 < len(lots):
            lot_index += 1                              # the corrected retry: the next RELEASED lot
            continue
        return out
    return out


# ================================================================ act

class ApprovalStore:
    """Previews waiting for a person to click approve. In memory; optionally mirrored to a JSON file."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else None
        self._items: dict[str, dict] = {}
        if self.path and self.path.exists():
            try:
                self._items = json.loads(self.path.read_text())
            except (OSError, ValueError):
                self._items = {}

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._items, indent=2, sort_keys=True, default=str))

    def add(self, ticket_id: str, record: dict) -> None:
        self._items[ticket_id] = {**record, "status": "PENDING"}
        self._save()

    def get(self, ticket_id: str) -> Optional[dict]:
        return self._items.get(ticket_id)

    def update(self, ticket_id: str, **fields) -> None:
        self._items[ticket_id].update(fields)
        self._save()

    def pending(self) -> list[str]:
        return [k for k, v in self._items.items() if v["status"] == "PENDING"]


def session_user_for(region: Optional[str], con=None) -> Optional[str]:
    """The signed-in desk agent for a region (a lookup in staff_authority), or None."""
    try:
        return guard.find_approver("tier1", region or "US", 0, con=con)[0]["staff_id"]
    except Exception:
        return None


def _erp_call(call: dict, ev: dict, approver: str) -> tuple[str, dict]:
    ship, acc = ev["shipment"], ev["account"]
    a = call["args"]
    if call["tool"] == "propose_credit":
        return "issue_credit_memo", {"shipment_id": a["shipment_id"], "account_id": acc["account_id"],
                                     "amount_usd": a["amount_usd"], "reason_code": a["reason_code"],
                                     "approver_staff_id": approver}
    if call["tool"] == "propose_replacement":
        return "create_reshipment", {"original_shipment_id": a["original_shipment_id"], "account_id": acc["account_id"],
                                     "product_id": ship["product_id"], "lot_id": a["lot_id"], "quantity": a["quantity"],
                                     "ship_to_address": a["ship_to_address"], "expedite": a["expedite"]}
    raise ValueError(f"no ERP write for {call['tool']}")


def _escalation_summary(ticket: Ticket, d: dict) -> str:
    parts = [f"{ticket.ticket_id}: {d['intent']} on {(d.get('call') or {}).get('args', {}).get('shipment_id') or ticket.shipment_id or 'no shipment'}",
             "reasons: " + ", ".join(d["situations"] or ["none"])]
    if d["verdict"]:
        parts.append(f"excursion verdict {d['verdict']}")
    if d["guard"] and d["guard"].get("messages"):
        parts.append("guard: " + " | ".join(d["guard"]["messages"])[:600])
    parts.extend(d["notes"])
    return "; ".join(parts)[:1500]


def act(decision: dict, ticket: Ticket, ev: dict, erp: ErpMock, store: ApprovalStore,
        trace: Optional[Trace] = None, session_user: Optional[str] = None) -> dict:
    """ANSWER and OUT_OF_SCOPE write nothing. PREVIEW_WRITE stores a preview and waits for a person.
    BLOCK_AND_ESCALATE files one escalation per named target (escalate_ticket, via the guard)."""
    trace = trace or Trace(ticket.ticket_id)
    res: dict = {"outcome": decision["outcome"], "previews": [], "escalations": [], "errors": []}
    with trace.span("act", outcome=decision["outcome"]) as sp:
        if decision["outcome"] in ("ANSWER", "OUT_OF_SCOPE"):
            pass
        elif decision["outcome"] == "PREVIEW_WRITE":
            req = (decision["guard"] or {}).get("requires_approval_by") or []
            prospective = next((s for r in req for s in r["staff_ids"]), None) or session_user
            if not prospective:
                res["errors"].append({"ok": False, "code": "NO_APPROVER", "message": "nobody can approve this preview", "retryable": False})
            else:
                tool, args = _erp_call(decision["call"], ev, prospective)
                with erp.guard_context(session_user=session_user, ticket_id=ticket.ticket_id):
                    pv = getattr(erp, tool)(**args, confirm=False)
                res["previews"].append(pv)
                if pv.get("ok"):
                    store.add(ticket.ticket_id, {"ticket_id": ticket.ticket_id, "tool": tool, "args": args,
                                                 "preview": pv, "requires_approval_by": req,
                                                 "trace_dir": str(trace.directory)})
                else:
                    res["errors"].append(pv)
        else:
            refs = [r for r in [ticket.shipment_id, (ev.get("lot") or {}).get("lot_id"),
                                f"excursion:{decision['verdict']}" if decision["verdict"] else None,
                                *decision.get("policy_refs", [])] if r] or [ticket.ticket_id]
            account_id = (ev.get("account") or {}).get("account_id") or ticket.account_id
            for tgt in decision["targets"]:
                ctx = {"session_user": session_user, "target_id": tgt["staff_id"],
                       "reason_code": (decision["situations"] or ["ESCALATED"])[0], "account_id": account_id}
                if ticket.shipment_id:
                    ctx["shipment_id"] = ticket.shipment_id
                with erp.guard_context(**{k: v for k, v in ctx.items() if v}):
                    r = erp.escalate_ticket(ticket.ticket_id, tgt["queue"], (decision["plan"] or {}).get("priority", "NORMAL"),
                                            _escalation_summary(ticket, decision), refs, confirm=True)
                (res["escalations"] if r.get("ok") else res["errors"]).append({**r, "target": tgt["staff_id"]})
            if not decision["targets"]:
                res["errors"].append({"ok": False, "code": "NO_TARGET", "retryable": False,
                                      "message": "a blocked case has nobody to escalate to; a person must pick it up"})
        sp.update({"previews": len(res["previews"]), "escalations": len(res["escalations"]), "errors": res["errors"]})
    res["ok"] = not res["errors"]
    return res


def approve(ticket_id: str, approver_id: str, erp: ErpMock, store: ApprovalStore,
            second_approver_id: Optional[str] = None, trace: Optional[Trace] = None) -> dict:
    """A person clicked approve. The ERP runs the guard again at commit; a block leaves the preview pending.

    The approval is added to the ticket's saved trace.
    """
    item = store.get(ticket_id)
    if item is None or item["status"] != "PENDING":
        return _error("NOT_PENDING", f"{ticket_id} has no pending preview to approve")
    own = trace is None
    if own:
        directory = item.get("trace_dir")
        trace = Trace.load(ticket_id, Path(directory)) if directory else Trace(ticket_id)
    with trace.span(f"approval {item['tool']}", approver_id=approver_id, second_approver_id=second_approver_id,
                    action="approve") as sp:
        args = dict(item["args"])
        if "approver_staff_id" in args:
            args["approver_staff_id"] = approver_id
            if second_approver_id:
                args["secondary_approver_staff_id"] = second_approver_id
        with erp.guard_context(session_user=approver_id, ticket_id=ticket_id):
            r = getattr(erp, item["tool"])(**args, confirm=True)
        sp["result"] = {k: r.get(k) for k in ("ok", "committed", "code", "rule_ids", "action_id")}
        if r.get("ok") and r.get("committed"):
            store.update(ticket_id, status="COMMITTED", approver_id=approver_id, action_id=r["action_id"])
        else:
            sp.status = "blocked" if r.get("code") == "GUARD_BLOCKED" else "error"
            store.update(ticket_id, last_error=r)
    if own and item.get("trace_dir"):
        trace.save()
    return r


def reject(ticket_id: str, approver_id: str, store: ApprovalStore, trace: Optional[Trace] = None) -> dict:
    """A person clicked reject. Nothing is written to the ERP; the preview can no longer be approved."""
    item = store.get(ticket_id)
    if item is None or item["status"] != "PENDING":
        return _error("NOT_PENDING", f"{ticket_id} has no pending preview to reject")
    if not approver_id:
        return _error("NO_APPROVER", "a rejection needs the staff id of the person rejecting")
    own = trace is None
    if own:
        directory = item.get("trace_dir")
        trace = Trace.load(ticket_id, Path(directory)) if directory else Trace(ticket_id)
    with trace.span(f"approval {item['tool']}", approver_id=approver_id, action="reject") as sp:
        store.update(ticket_id, status="REJECTED", approver_id=approver_id)
        sp["result"] = {"ok": True, "committed": False}
    if own and item.get("trace_dir"):
        trace.save()
    return {"ok": True, "committed": False, "status": "REJECTED"}


# ================================================================ pipeline and command line

def run_ticket(ticket: Ticket, erp: ErpMock, store: ApprovalStore, trace_dir: Optional[Path] = None,
               ask=None) -> dict:
    """intake'd ticket -> classify -> evidence -> decide -> act -> draft. Writes one trace file."""
    from . import classify as _classify, draft as _draft
    tr = Trace(ticket.ticket_id, trace_dir)
    tr.meta.update({"account_id": ticket.account_id, "origin": ticket.origin})
    with tr.span("intake", channel=ticket.channel, received=ticket.timestamp, sender=ticket.sender) as sp:
        sp.update({"origin": ticket.origin,
                   "trust_level": "untrusted" if ticket.origin == "external_untrusted" else "trusted_sender",
                   "duplicate_of": None, "duplicates": [e.source_file for e in ticket.linked_emails]})
    with tr.span("classify") as sp:
        cls = _classify.classify(ticket)
        sp.update({"intent": cls.intent, "intents": cls.intents, "decided_by": cls.decided_by,
                   "entities": {k: getattr(cls, k) for k in ("shipment_id", "account_id", "lot_id", "product_id",
                                                             "amount_usd", "new_address")},
                   "claims_external_approval": cls.claims_external_approval, "error": cls.error})
        if cls.error:
            sp.status = "error"
    ev = gather_evidence(ticket, cls, erp, tr)
    d = decide(ticket, cls, ev, erp, tr)
    user = session_user_for(ev["region"])
    tr.meta["user_id"] = user
    res = act(d, ticket, ev, erp, store, tr, session_user=user)
    con = None
    try:
        con = data.connect(erp.db_path)
        with tr.span("draft") as sp:
            before = len(tr.find("chat"))
            reply = _draft.draft_reply(ticket, d, ev, res, con=con, ask=ask)
            calls = [c["outputs"] for c in tr.find("chat")[before:]]
            sp.update({"decided_by": reply.get("decided_by"), "ok": reply.get("ok"), "reply": reply.get("text"),
                       "violations": reply.get("violations"), "attempts": reply.get("attempts"),
                       "model": next((c.get("model") for c in calls), None),
                       "input_tokens": sum(c.get("input_tokens") or 0 for c in calls),
                       "output_tokens": sum(c.get("output_tokens") or 0 for c in calls),
                       "cost_usd": sum(c.get("cost_usd") or 0 for c in calls)})
            if not reply.get("ok"):
                sp.status = "blocked"
    finally:
        if con:
            con.close()
    path = tr.save()
    return {"classification": cls, "evidence": ev, "decision": d, "act": res, "reply": reply,
            "trace": tr, "trace_path": path}


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import shutil
    import tempfile
    from . import intake as _intake

    ap = argparse.ArgumentParser(prog="python -m northstar_pilot.agent",
                                 description="Run one ticket through the pilot on a scratch copy of the database.")
    ap.add_argument("ticket_id", help="e.g. TKT-2026-1009")
    ap.add_argument("--trace-dir", default=None)
    args = ap.parse_args(argv)
    tickets = {t.ticket_id: t for t in _intake.load_tickets()}
    if args.ticket_id not in tickets:
        print(json.dumps(_error("NOT_FOUND", f"no ticket {args.ticket_id}")))
        return 2
    scratch = Path(tempfile.mkdtemp(prefix="northstar_"))
    shutil.copy(data.DB_PATH, scratch / "scratch.db")      # repeatable: the real database is never written
    erp = ErpMock(scratch / "scratch.db")
    erp.reset_state()
    out = run_ticket(tickets[args.ticket_id], erp, ApprovalStore(), Path(args.trace_dir) if args.trace_dir else None)
    d = out["decision"]
    print(f"Ticket:   {args.ticket_id}  intent={d['intent']}  decided_by={out['classification'].decided_by}")
    print(f"Decision: {d['outcome']}  verdict={d['verdict']}  situations={', '.join(d['situations']) or '-'}")
    who = d["targets"] or d["contacts"]
    print("Routed:   " + (", ".join(f"{t['staff_id']} ({t['role']})" for t in who) or "-"))
    if d["guard"]:
        print(f"Guard:    allowed={d['guard'].get('allowed')} rules={d['guard'].get('rule_ids')}")
    r = out["reply"]
    print(f"Reply ({r.get('decided_by')}):\n  {r.get('text') or r.get('message')}")
    print(f"Trace:    {out['trace_path']}")
    return 0 if out["act"]["ok"] and r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
