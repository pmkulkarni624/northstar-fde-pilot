"""The pipeline: intake -> classify -> evidence -> decide -> act -> draft.

A fixed workflow. Code decides the path; the model only reads (classify fallback) and
writes (draft). No policy rule lives in this file: rules are in guard.py and excursion.py.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Optional

from . import data, excursion, glossary, policies
from .classify import Classification
from .erp_mock import ErpMock
from .intake import Ticket
from .trace import Trace

_POLICY_QUERY = {
    "excursion_clearance": "excursion cumulative hours stability budget terminal breach quarantine QA",
    "credit_request": "credit memo approval authority limit carrier subrogation",
    "reship_request": "replacement emergency reshipment approval",
    "reroute_request": "reroute address verified controlled substance licence",
    "hold_release": "quarantine release hold QA sign-off compliance block",
    "stock_check": "released stock available expiry",
    "status_check": "shipment status lot expiry",
    "approver_question": "escalation coverage approver leave",
}


def _error(code: str, message: str, retryable: bool = False) -> dict:
    return {"ok": False, "code": code, "message": message, "retryable": retryable}


def _dump(x: Any) -> Any:
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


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
            if ev["excursion"].get("ok"):
                gev["excursion_verdict"] = ev["excursion"]["verdict"]
            else:
                ev["errors"].append({"lookup": "excursion", **{k: ev["excursion"].get(k) for k in ("code", "message", "retryable")}})
            ev["glossary"] = glossary.resolve_terms(f"{ticket.subject}\n{ticket.body}", gev)
            sp["verdict"] = ev["excursion"].get("verdict")
            sp["glossary"] = ev["glossary"]
    else:
        ev["glossary"] = glossary.resolve_terms(f"{ticket.subject}\n{ticket.body}", {})

    with trace.span("policies", intent=cls.intent, region=ev["region"]) as sp:
        if cls.intent != "out_of_scope":
            q = _POLICY_QUERY.get(cls.intent, "")
            if cls.intent == "policy_question":
                q = f"{ticket.subject} {ticket.body}"
            prod = ev["product"] or {}
            q = f"{q} {prod.get('product_class', '')} {prod.get('product_name', '')}".strip()
            try:
                hits = policies.retrieve(q, ev["region"] or "US", 3)
            except Exception as e:  # policy index unavailable: recorded, never silent
                hits = []
                ev["errors"].append({"lookup": "policies", **_error("POLICY_UNAVAILABLE", str(e), True)})
            ev["policies"] = [{"citation": h.chunk.citation, "doc_id": h.chunk.doc_id, "version": h.chunk.version,
                               "section": h.chunk.section, "section_no": h.chunk.section_no,
                               "text": h.chunk.text, "score": round(h.score, 3)} for h in hits]
        sp["citations"] = [p["citation"] for p in ev["policies"]]

    ev["ok"] = not ev["errors"]
    return ev
