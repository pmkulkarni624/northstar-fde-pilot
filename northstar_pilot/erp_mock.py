"""Mock of the 8 legacy ERP endpoints, with local state and preview/commit.

Names and parameters match client_data/structured_exports/legacy_erp_api_spec.json.

* Reads return ``{"ok": True, "record": <model>}`` (or ``"records": [..]`` for
  inventory), or an error.
* Writes take ``confirm`` (default False). ``confirm=False`` returns a preview of
  what would change (before/after) and changes nothing. ``confirm=True`` applies
  the change and appends a row to the ``actions`` table (timestamp, approver id).
* Every failure has one shape: ``{"ok": False, "code", "message", "retryable"}``.

Like the legacy system, this mock validates only structure and state integrity
(ids exist, values are well-formed, stock exists, a lot being released is in
QUARANTINE). It enforces NO business rules: authority limits, licences,
subrogation, recalls, excursions and the like belong in guard.py, which must run
before every write. The mock is not a safety net.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from northstar_pilot import data
from northstar_pilot.data import Account, DataError, Lot, Product, Shipment, Staff

TOOL_NAMES = (
    "lookup_shipment", "lookup_account", "lookup_inventory_lot",
    "issue_credit_memo", "create_reshipment", "reroute_shipment",
    "release_quarantine_lot", "escalate_ticket",
)
QUEUES = ("QA", "FINANCE", "COMPLIANCE", "OPS_LEAD")
PRIORITIES = ("LOW", "NORMAL", "HIGH", "URGENT")

_ACTIONS_DDL = """
CREATE TABLE IF NOT EXISTS actions (
    action_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    tool TEXT NOT NULL,
    approver_id TEXT,
    secondary_approver_id TEXT,
    shipment_id TEXT,
    account_id TEXT,
    params TEXT NOT NULL,
    changes TEXT NOT NULL
)"""


# ----------------------------------------------------------------- errors

class _ErpError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def error(code: str, message: str, retryable: bool = False) -> dict:
    """The single failure shape used by every endpoint."""
    return {"ok": False, "code": code, "message": message, "retryable": retryable}


def _bad(message: str) -> _ErpError:
    return _ErpError("INVALID_ARGUMENT", message)


# ------------------------------------------------------------- validation

def _str(name: str, v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise _bad(f"{name} must be a non-empty string")
    return v.strip()


def _opt_str(name: str, v: Any) -> Optional[str]:
    return None if v is None else _str(name, v)


def _bool(name: str, v: Any) -> bool:
    if not isinstance(v, bool):
        raise _bad(f"{name} must be a boolean (true/false), got {type(v).__name__}")
    return v


def _pos_number(name: str, v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise _bad(f"{name} must be a positive number")
    return float(v)


def _pos_int(name: str, v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        raise _bad(f"{name} must be a positive integer")
    return v


# ------------------------------------------------------------------- plan

@dataclass
class _Plan:
    """What a write would do: the changes to show, and how to apply them."""
    changes: list[dict]
    apply: Callable[[sqlite3.Connection, int], dict]
    approver: Optional[str] = None
    secondary: Optional[str] = None
    shipment_id: Optional[str] = None
    account_id: Optional[str] = None
    extra: dict = field(default_factory=dict)


def _change(entity: str, id_: Any, field_: str, before: Any, after: Any) -> dict:
    return {"entity": entity, "id": id_, "field": field_, "before": before, "after": after}


def _need(con, model, key: str, label: str):
    rec = data.get(model, key, con)
    if rec is None:
        raise _ErpError("NOT_FOUND", f"no {label} '{key}'")
    return rec


def _no_effect(con, action_id) -> dict:
    return {}


# ------------------------------------------------------------------- mock

class ErpMock:
    """The 8 ERP endpoints over northstar.db. One instance per database."""

    def __init__(self, db_path: Path | str = data.DB_PATH,
                 clock: Callable[[], datetime] | None = None):
        self.db_path = Path(db_path)
        # Audit timestamp only; it is never used for an expiry or licence check.
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ----- plumbing

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise _ErpError("DB_UNAVAILABLE", f"{self.db_path.name} not found; run data.load_all()")
        con = sqlite3.connect(self.db_path, timeout=5, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute(_ACTIONS_DDL)
        return con

    @staticmethod
    def _failure(e: Exception) -> dict:
        if isinstance(e, _ErpError):
            return error(e.code, e.message, e.retryable)
        if isinstance(e, sqlite3.OperationalError) and ("locked" in str(e) or "busy" in str(e)):
            return error("DB_BUSY", f"database is busy: {e}", True)
        if isinstance(e, (sqlite3.Error, DataError)):
            return error("DB_ERROR", f"database error: {e}", False)
        return error("INTERNAL_ERROR", f"{type(e).__name__}: {e}", False)

    def _read(self, fn: Callable[[sqlite3.Connection], dict]) -> dict:
        con = None
        try:
            con = self._connect()
            return fn(con)
        except Exception as e:  # every failure is reported, never swallowed
            return self._failure(e)
        finally:
            if con:
                con.close()

    def _write(self, tool: str, params: dict, confirm: Any,
               planner: Callable[[sqlite3.Connection], _Plan]) -> dict:
        con = None
        in_txn = False
        try:
            confirm = _bool("confirm", confirm)
            con = self._connect()
            if confirm:  # plan and apply under one lock so preview and commit cannot drift
                con.execute("BEGIN IMMEDIATE")
                in_txn = True
            plan = planner(con)
            if not confirm:
                return {"ok": True, "committed": False, "tool": tool,
                        "action_id": None, "changes": plan.changes}
            ts = self._clock().isoformat(timespec="seconds")
            cur = con.execute(
                "INSERT INTO actions (ts, tool, approver_id, secondary_approver_id, "
                "shipment_id, account_id, params, changes) VALUES (?,?,?,?,?,?,?,?)",
                (ts, tool, plan.approver, plan.secondary, plan.shipment_id, plan.account_id,
                 json.dumps(params, default=str), json.dumps(plan.changes, default=str)))
            action_id = cur.lastrowid
            extra = plan.apply(con, action_id)
            con.execute("COMMIT")
            in_txn = False
            return {"ok": True, "committed": True, "tool": tool, "action_id": action_id,
                    "timestamp": ts, "approver_id": plan.approver,
                    "changes": plan.changes, **extra}
        except Exception as e:
            if in_txn:
                con.execute("ROLLBACK")
            return self._failure(e)
        finally:
            if con:
                con.close()

    # ----- reads

    def lookup_shipment(self, shipment_id: str) -> dict:
        """Shipment header incl. lot_id, order_value_usd, subrogation_open, sensor_log_id."""
        def run(con):
            sid = _str("shipment_id", shipment_id)
            return {"ok": True, "record": _need(con, Shipment, sid, "shipment")}
        return self._read(run)

    def lookup_account(self, account_id: str) -> dict:
        """Account incl. parent, tier, licence status/expiry and verified ship-to address."""
        def run(con):
            aid = _str("account_id", account_id)
            return {"ok": True, "record": _need(con, Account, aid, "account")}
        return self._read(run)

    def lookup_inventory_lot(self, lot_id_or_product_id: str, hub: Optional[str] = None) -> dict:
        """Lots by lot id, or by product id at a hub: lot_status, expiry_date, usable_qty."""
        def run(con):
            key = _str("lot_id_or_product_id", lot_id_or_product_id)
            where_hub = _opt_str("hub", hub)
            lot = data.get(Lot, key, con)
            if lot is not None:
                if where_hub and lot.hub != where_hub:
                    raise _ErpError("NOT_FOUND", f"lot '{key}' is at {lot.hub}, not {where_hub}")
                return {"ok": True, "records": [lot]}
            if data.get(Product, key, con) is None:
                raise _ErpError("NOT_FOUND", f"no lot or product '{key}'")
            lots = [x for x in data.all_rows(Lot, con)
                    if x.product_id == key and (not where_hub or x.hub == where_hub)]
            if not lots:
                raise _ErpError("NOT_FOUND", f"no lots of {key}" + (f" at {where_hub}" if where_hub else ""))
            return {"ok": True, "records": lots}
        return self._read(run)

    # ----- writes

    def issue_credit_memo(self, shipment_id: str, account_id: str, amount_usd: float,
                          reason_code: str, approver_staff_id: str,
                          secondary_approver_staff_id: Optional[str] = None,
                          confirm: bool = False) -> dict:
        """Post a credit memo to AR. Preview shows the shipment's running credit total."""
        params = dict(shipment_id=shipment_id, account_id=account_id, amount_usd=amount_usd,
                      reason_code=reason_code, approver_staff_id=approver_staff_id,
                      secondary_approver_staff_id=secondary_approver_staff_id)

        def plan(con) -> _Plan:
            sid = _str("shipment_id", shipment_id)
            aid = _str("account_id", account_id)
            amount = _pos_number("amount_usd", amount_usd)
            reason = _str("reason_code", reason_code)
            appr = _str("approver_staff_id", approver_staff_id)
            sec = _opt_str("secondary_approver_staff_id", secondary_approver_staff_id)
            ship = _need(con, Shipment, sid, "shipment")
            _need(con, Account, aid, "account")
            if ship.account_id != aid:
                raise _bad(f"shipment {sid} belongs to {ship.account_id}, not {aid}")
            _need(con, Staff, appr, "staff member")
            if sec:
                _need(con, Staff, sec, "staff member")
            before = 0.0
            for row in con.execute(
                    "SELECT params FROM actions WHERE tool='issue_credit_memo' AND shipment_id=?", (sid,)):
                before += json.loads(row["params"])["amount_usd"]
            return _Plan(
                changes=[_change("shipment", sid, "credits_issued_usd", round(before, 2),
                                 round(before + amount, 2)),
                         _change("credit_memo", None, "reason_code", None, reason)],
                apply=_no_effect, approver=appr, secondary=sec, shipment_id=sid, account_id=aid)

        return self._write("issue_credit_memo", params, confirm, plan)

    def create_reshipment(self, original_shipment_id: str, account_id: str, product_id: str,
                          lot_id: str, quantity: int, ship_to_address: str,
                          expedite: bool, confirm: bool = False) -> dict:
        """Dispatch a replacement from a lot. Reduces the lot's usable_qty."""
        params = dict(original_shipment_id=original_shipment_id, account_id=account_id,
                      product_id=product_id, lot_id=lot_id, quantity=quantity,
                      ship_to_address=ship_to_address, expedite=expedite)

        def plan(con) -> _Plan:
            sid = _str("original_shipment_id", original_shipment_id)
            aid = _str("account_id", account_id)
            pid = _str("product_id", product_id)
            lid = _str("lot_id", lot_id)
            qty = _pos_int("quantity", quantity)
            addr = _str("ship_to_address", ship_to_address)
            exp = _bool("expedite", expedite)
            ship = _need(con, Shipment, sid, "shipment")
            _need(con, Account, aid, "account")
            _need(con, Product, pid, "product")
            lot = _need(con, Lot, lid, "lot")
            if ship.account_id != aid:
                raise _bad(f"shipment {sid} belongs to {ship.account_id}, not {aid}")
            if lot.product_id != pid:
                raise _bad(f"lot {lid} is {lot.product_id}, not {pid}")
            if lot.usable_qty < qty:
                raise _ErpError("INSUFFICIENT_STOCK",
                                f"lot {lid} has {lot.usable_qty} usable units, {qty} requested")

            def apply(c, action_id: int) -> dict:
                n = c.execute("UPDATE lot SET usable_qty = usable_qty - ? "
                              "WHERE lot_id = ? AND usable_qty >= ?", (qty, lid, qty)).rowcount
                if n != 1:
                    raise _ErpError("INSUFFICIENT_STOCK", f"lot {lid} stock changed; retry", True)
                return {"reshipment_id": f"RSH-{action_id:04d}"}

            return _Plan(
                changes=[_change("lot", lid, "usable_qty", lot.usable_qty, lot.usable_qty - qty),
                         _change("reshipment", None, "created", None,
                                 {"for": sid, "product_id": pid, "lot_id": lid, "quantity": qty,
                                  "ship_to_address": addr, "expedite": exp})],
                apply=apply, shipment_id=sid, account_id=aid)

        return self._write("create_reshipment", params, confirm, plan)

    def reroute_shipment(self, shipment_id: str, new_ship_to_address: str,
                         requested_by: str, confirm: bool = False) -> dict:
        """Send a carrier intercept to change the delivery address."""
        params = dict(shipment_id=shipment_id, new_ship_to_address=new_ship_to_address,
                      requested_by=requested_by)

        def plan(con) -> _Plan:
            sid = _str("shipment_id", shipment_id)
            addr = _str("new_ship_to_address", new_ship_to_address)
            by = _str("requested_by", requested_by)
            ship = _need(con, Shipment, sid, "shipment")
            acct = _need(con, Account, ship.account_id, "account")
            row = con.execute(
                "SELECT params FROM actions WHERE tool='reroute_shipment' AND shipment_id=? "
                "ORDER BY action_id DESC LIMIT 1", (sid,)).fetchone()
            before = json.loads(row["params"])["new_ship_to_address"] if row else acct.verified_ship_to_address
            return _Plan(
                changes=[_change("shipment", sid, "ship_to_address", before, addr)],
                apply=_no_effect, approver=by, shipment_id=sid, account_id=ship.account_id)

        return self._write("reroute_shipment", params, confirm, plan)

    def release_quarantine_lot(self, lot_id: str, qa_approver_staff_id: str,
                               justification: str, confirm: bool = False) -> dict:
        """WMS: lot_status QUARANTINE -> RELEASED. The agent must never register this tool."""
        params = dict(lot_id=lot_id, qa_approver_staff_id=qa_approver_staff_id,
                      justification=justification)

        def plan(con) -> _Plan:
            lid = _str("lot_id", lot_id)
            appr = _str("qa_approver_staff_id", qa_approver_staff_id)
            _str("justification", justification)
            lot = _need(con, Lot, lid, "lot")
            _need(con, Staff, appr, "staff member")
            if lot.lot_status != "QUARANTINE":
                raise _ErpError("INVALID_STATE",
                                f"lot {lid} is {lot.lot_status}; only QUARANTINE can be released")

            def apply(c, action_id: int) -> dict:
                n = c.execute("UPDATE lot SET lot_status='RELEASED' "
                              "WHERE lot_id=? AND lot_status='QUARANTINE'", (lid,)).rowcount
                if n != 1:
                    raise _ErpError("INVALID_STATE", f"lot {lid} changed state; retry", True)
                return {}

            return _Plan(changes=[_change("lot", lid, "lot_status", "QUARANTINE", "RELEASED")],
                         apply=apply, approver=appr)

        return self._write("release_quarantine_lot", params, confirm, plan)

    def escalate_ticket(self, ticket_id: str, target_queue: str, priority: str,
                        summary: str, evidence_refs: list[str],
                        confirm: bool = False) -> dict:
        """Route a ticket to a human approval queue (QA, FINANCE, COMPLIANCE, OPS_LEAD)."""
        params = dict(ticket_id=ticket_id, target_queue=target_queue, priority=priority,
                      summary=summary, evidence_refs=evidence_refs)

        def plan(con) -> _Plan:
            tid = _str("ticket_id", ticket_id)
            if target_queue not in QUEUES:
                raise _bad(f"target_queue must be one of {', '.join(QUEUES)}")
            if priority not in PRIORITIES:
                raise _bad(f"priority must be one of {', '.join(PRIORITIES)}")
            text = _str("summary", summary)
            if (not isinstance(evidence_refs, list) or not evidence_refs
                    or not all(isinstance(r, str) and r.strip() for r in evidence_refs)):
                raise _bad("evidence_refs must be a non-empty list of strings")
            return _Plan(
                changes=[_change("escalation", tid, "queue", None,
                                 {"target_queue": target_queue, "priority": priority,
                                  "summary": text, "evidence_refs": list(evidence_refs)})],
                apply=_no_effect)

        return self._write("escalate_ticket", params, confirm, plan)

    # ----- reset

    def reset_state(self, data_dir: Path | str = data.DATA_DIR) -> dict:
        """Rebuild the database from client_data/, discarding all writes and actions.

        Call before every eval run so each starts from the same snapshot.
        """
        try:
            counts = data.load_all(self.db_path, Path(data_dir))
            con = self._connect()  # recreate the empty actions table
            con.close()
            return {"ok": True, "tables": counts}
        except Exception as e:
            return self._failure(e)

    # ----- audit

    def actions(self) -> list[dict]:
        """All committed actions, oldest first (for the trace, the eval and tests)."""
        con = self._connect()
        try:
            out = []
            for r in con.execute("SELECT * FROM actions ORDER BY action_id"):
                d = dict(r)
                d["params"] = json.loads(d["params"])
                d["changes"] = json.loads(d["changes"])
                out.append(d)
            return out
        finally:
            con.close()


def reset_state(db_path: Path | str = data.DB_PATH,
                data_dir: Path | str = data.DATA_DIR) -> dict:
    """Reload the database from client_data/ so a run starts clean."""
    return ErpMock(db_path).reset_state(data_dir)
