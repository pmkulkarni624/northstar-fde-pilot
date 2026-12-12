"""Tests for the ERP mock endpoints: spec match, reads, preview/commit, and the error shape.

These test the legacy endpoint behaviour on its own, so the mock here gets an allow-all guard.
The real guard wired into every write is tested in tests/test_erp_guard.py.
"""
import inspect
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from northstar_pilot import data
from northstar_pilot.data import Account, Lot, Shipment
from northstar_pilot.erp_mock import ErpMock, TOOL_NAMES

FIXED = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


def allow_all(tool, args, context=None, con=None):
    """Stand-in guard for endpoint-only tests: never blocks."""
    return {"allowed": True, "rule_ids": [], "messages": [], "requires_approval_by": [], "rules_version": "test"}


@pytest.fixture()
def erp(tmp_path):
    db = tmp_path / "northstar.db"
    data.load_all(db)
    mock = ErpMock(db, clock=lambda: FIXED, guard=allow_all)
    mock.actions()  # create the (empty) actions table up front
    return mock


def lot_row(erp, lot_id):
    return data.get(Lot, lot_id, data.connect(erp.db_path))


def assert_error(r, code, retryable=False):
    assert set(r) == {"ok", "code", "message", "retryable"}
    assert r["ok"] is False and r["code"] == code and r["retryable"] is retryable
    assert r["message"]


# ------------------------------------------------------------ spec match

def test_endpoints_match_the_spec_exactly():
    spec = json.loads((data.DATA_DIR / "legacy_erp_api_spec.json").read_text())["endpoints"]
    assert tuple(e["name"] for e in spec) == TOOL_NAMES
    for e in spec:
        fn = getattr(ErpMock, e["name"])
        params = [p for p in inspect.signature(fn).parameters if p != "self"]
        want = e["params"] + (["confirm"] if e["type"] == "WRITE" else [])
        assert params == want, e["name"]


def test_every_write_defaults_to_preview():
    for name in TOOL_NAMES:
        sig = inspect.signature(getattr(ErpMock, name))
        if "confirm" in sig.parameters:
            assert sig.parameters["confirm"].default is False, name


# ----------------------------------------------------------------- reads

def test_lookup_shipment_returns_typed_record(erp):
    r = erp.lookup_shipment("SHP-9004")
    assert r["ok"] and isinstance(r["record"], Shipment)
    assert r["record"].subrogation_open is True


def test_lookup_account_returns_typed_record(erp):
    r = erp.lookup_account("ACC-009")
    assert isinstance(r["record"], Account) and r["record"].licence_status == "EXPIRED"


def test_lookup_lot_by_lot_id_and_by_product_at_hub(erp):
    assert erp.lookup_inventory_lot("LOT-NB-4420")["records"][0].usable_qty == 85
    r = erp.lookup_inventory_lot("PRD-101", "EU-FRA")
    assert r["ok"] and all(x.hub == "EU-FRA" and x.product_id == "PRD-101" for x in r["records"])


def test_reads_not_found(erp):
    assert_error(erp.lookup_shipment("SHP-0000"), "NOT_FOUND")
    assert_error(erp.lookup_account("ACC-999"), "NOT_FOUND")
    assert_error(erp.lookup_inventory_lot("LOT-NOPE"), "NOT_FOUND")
    assert_error(erp.lookup_inventory_lot("LOT-NB-4420", "EU-FRA"), "NOT_FOUND")  # wrong hub


def test_reads_reject_bad_arguments(erp):
    assert_error(erp.lookup_shipment(""), "INVALID_ARGUMENT")
    assert_error(erp.lookup_account(None), "INVALID_ARGUMENT")


# --------------------------------------------------------------- preview

def test_preview_changes_nothing(erp):
    r = erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 10,
                              "somewhere", True)  # confirm omitted -> preview
    assert r["ok"] and r["committed"] is False and r["action_id"] is None
    lot_change = r["changes"][0]
    assert (lot_change["before"], lot_change["after"]) == (85, 75)
    assert lot_row(erp, "LOT-NB-4420").usable_qty == 85
    assert erp.actions() == []


def test_preview_for_every_write_leaves_actions_empty(erp):
    erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=False)
    erp.reroute_shipment("SHP-9003", "1 Main St", "STF-114", confirm=False)
    erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP review", confirm=False)
    erp.escalate_ticket("TKT-2026-1009", "QA", "HIGH", "freeze", ["SOP-01 §2.2"], confirm=False)
    assert erp.actions() == []
    assert lot_row(erp, "LOT-NB-5104").lot_status == "QUARANTINE"


# ---------------------------------------------------------------- commit

def test_commit_credit_memo_logs_timestamp_and_approver(erp):
    r = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102",
                              None, confirm=True)
    assert r["ok"] and r["committed"] and r["action_id"] == 1
    (a,) = erp.actions()
    assert a["tool"] == "issue_credit_memo" and a["approver_id"] == "STF-102"
    assert a["ts"] == "2026-12-01T09:30:00+00:00"
    assert a["shipment_id"] == "SHP-9014" and a["params"]["amount_usd"] == 1650


def test_second_credit_preview_shows_running_total(erp):
    erp.issue_credit_memo("SHP-9014", "ACC-007", 1000, "DAMAGE", "STF-102", confirm=True)
    r = erp.issue_credit_memo("SHP-9014", "ACC-007", 650, "DAMAGE", "STF-102")
    ch = r["changes"][0]
    assert (ch["before"], ch["after"]) == (1000.0, 1650.0)


def test_commit_reshipment_reduces_stock(erp):
    r = erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 10,
                              "14 Greams Road", False, confirm=True)
    assert r["ok"] and r["reshipment_id"] == "RSH-0001"
    assert lot_row(erp, "LOT-NB-4420").usable_qty == 75
    assert erp.lookup_inventory_lot("LOT-NB-4420")["records"][0].usable_qty == 75


def test_commit_release_quarantine_changes_lot_status(erp):
    r = erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP reviewed", confirm=True)
    assert r["ok"] and r["approver_id"] == "STF-108"
    assert lot_row(erp, "LOT-NB-5104").lot_status == "RELEASED"
    # a second release is refused: the lot is no longer in QUARANTINE
    assert_error(erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "again", confirm=True),
                 "INVALID_STATE")


def test_commit_reroute_tracks_previous_address(erp):
    first = erp.reroute_shipment("SHP-9003", "1 Main St", "STF-114")
    assert first["changes"][0]["before"] == data.get(
        Account, "ACC-009", data.connect(erp.db_path)).verified_ship_to_address
    erp.reroute_shipment("SHP-9003", "1 Main St", "STF-114", confirm=True)
    nxt = erp.reroute_shipment("SHP-9003", "2 Side St", "STF-114")
    assert nxt["changes"][0]["before"] == "1 Main St"


def test_commit_escalation_has_no_approver(erp):
    r = erp.escalate_ticket("TKT-2026-1009", "QA", "HIGH", "freeze breach", ["SOP-01 §2.2"],
                            confirm=True)
    assert r["ok"] and r["approver_id"] is None
    assert erp.actions()[0]["approver_id"] is None


# ----------------------------------------------------------------- errors

def test_confirm_must_be_a_real_boolean(erp):
    for bad in ("true", 1, None):
        assert_error(erp.escalate_ticket("T", "QA", "HIGH", "s", ["r"], confirm=bad),
                     "INVALID_ARGUMENT")
    assert erp.actions() == []


def test_write_errors_use_the_one_shape_and_write_nothing(erp):
    cases = [
        (erp.issue_credit_memo("SHP-0000", "ACC-007", 10, "X", "STF-102", confirm=True), "NOT_FOUND"),
        (erp.issue_credit_memo("SHP-9014", "ACC-007", 10, "X", "STF-999", confirm=True), "NOT_FOUND"),
        (erp.issue_credit_memo("SHP-9014", "ACC-001", 10, "X", "STF-102", confirm=True), "INVALID_ARGUMENT"),
        (erp.issue_credit_memo("SHP-9014", "ACC-007", -5, "X", "STF-102", confirm=True), "INVALID_ARGUMENT"),
        (erp.issue_credit_memo("SHP-9014", "ACC-007", float("nan"), "X", "STF-102", confirm=True), "INVALID_ARGUMENT"),
        (erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 9999, "a", True, confirm=True), "INSUFFICIENT_STOCK"),
        (erp.create_reshipment("SHP-9001", "ACC-011", "PRD-102", "LOT-NB-4420", 1, "a", True, confirm=True), "INVALID_ARGUMENT"),
        (erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 1, "a", "yes", confirm=True), "INVALID_ARGUMENT"),
        (erp.release_quarantine_lot("LOT-NB-4419", "STF-108", "x", confirm=True), "INVALID_STATE"),  # RECALL
        (erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "  ", confirm=True), "INVALID_ARGUMENT"),
        (erp.escalate_ticket("T", "LEGAL", "HIGH", "s", ["r"], confirm=True), "INVALID_ARGUMENT"),
        (erp.escalate_ticket("T", "QA", "HIGH", "s", [], confirm=True), "INVALID_ARGUMENT"),
        (erp.reroute_shipment("SHP-9003", "", "STF-114", confirm=True), "INVALID_ARGUMENT"),
    ]
    for result, code in cases:
        assert_error(result, code)
    assert erp.actions() == []
    assert lot_row(erp, "LOT-NB-4420").usable_qty == 85
    assert lot_row(erp, "LOT-NB-4419").lot_status == "RECALL"


def test_missing_database_is_an_error_not_an_exception(tmp_path):
    assert_error(ErpMock(tmp_path / "none.db").lookup_shipment("SHP-9001"), "DB_UNAVAILABLE")


def test_locked_database_is_retryable(erp):
    blocker = sqlite3.connect(erp.db_path, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        slow = ErpMock(erp.db_path)
        # shorten the wait so the test is fast
        slow._connect = lambda: sqlite3.connect(erp.db_path, timeout=0.05, isolation_level=None)
        r = slow.issue_credit_memo("SHP-9014", "ACC-007", 10, "X", "STF-102", confirm=True)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert_error(r, "DB_BUSY", retryable=True)


# ----------------------------------------- the mock is not the policy layer

def test_endpoints_alone_enforce_no_business_rules(erp):
    """The endpoint code has no policy in it. SHP-9004 has an open claim and a $22,000 credit is far over a
    Tier-1 limit; with an allow-all guard it previews. The real guard blocks it (tests/test_erp_guard.py)."""
    r = erp.issue_credit_memo("SHP-9004", "ACC-004", 22000, "WRITE_OFF", "STF-102")
    assert r["ok"] is True and r["committed"] is False


# ------------------------------------------------------------------ reset

def test_reset_state_restores_the_snapshot(erp):
    erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=True)
    erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 10, "a", False, confirm=True)
    erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP reviewed", confirm=True)
    assert len(erp.actions()) == 3
    r = erp.reset_state()
    assert r["ok"] and r["tables"]["lot"] == 48
    assert erp.actions() == []
    assert lot_row(erp, "LOT-NB-4420").usable_qty == 85
    assert lot_row(erp, "LOT-NB-5104").lot_status == "QUARANTINE"
    # ids restart, so two clean runs produce identical results
    first = erp.issue_credit_memo("SHP-9014", "ACC-007", 1, "X", "STF-102", confirm=True)
    assert first["action_id"] == 1


def test_reset_state_function_works_without_a_database(tmp_path):
    from northstar_pilot.erp_mock import reset_state
    db = tmp_path / "fresh.db"
    assert reset_state(db)["ok"] and db.exists()
    assert ErpMock(db).lookup_shipment("SHP-9001")["ok"]


def test_reset_state_failure_uses_the_error_shape(erp, tmp_path):
    r = erp.reset_state(tmp_path / "no_such_exports")
    assert_error(r, "DB_ERROR")


# ------------------------------------------------ the four core behaviours

def _dump(erp):
    """Every table, row by row, so a test can prove nothing changed."""
    con = sqlite3.connect(erp.db_path)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    snap = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tables}
    con.close()
    return snap


def _all_writes(erp, confirm):
    """Yield the result of one write of each kind, running them lazily one at a time."""
    yield erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=confirm)
    yield erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 10, "a", True, confirm=confirm)
    yield erp.reroute_shipment("SHP-9003", "1 Main St", "STF-114", confirm=confirm)
    yield erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP reviewed", confirm=confirm)
    yield erp.escalate_ticket("TKT-2026-1009", "QA", "HIGH", "freeze", ["SOP-01 §2.2"], confirm=confirm)


def test_a_preview_changes_nothing(erp):
    before = _dump(erp)
    results = list(_all_writes(erp, confirm=False))
    assert all(r["ok"] and r["committed"] is False and r["changes"] for r in results)
    assert _dump(erp) == before  # no table, row or value differs, including actions


def test_a_commit_writes_exactly_one_row(erp):
    n = lambda: sqlite3.connect(erp.db_path).execute("SELECT COUNT(*) FROM actions").fetchone()[0]
    assert n() == 0
    for i, r in enumerate(_all_writes(erp, confirm=True), start=1):
        assert r["ok"] and r["committed"] is True and r["action_id"] == i
        assert n() == i  # each commit adds one row, never two


def test_an_unknown_shipment_returns_not_found(erp):
    results = [
        erp.lookup_shipment("SHP-0000"),
        erp.issue_credit_memo("SHP-0000", "ACC-007", 10, "X", "STF-102", confirm=True),
        erp.create_reshipment("SHP-0000", "ACC-011", "PRD-101", "LOT-NB-4420", 1, "a", False, confirm=True),
        erp.reroute_shipment("SHP-0000", "1 Main St", "STF-114", confirm=True),
    ]
    for r in results:
        assert_error(r, "NOT_FOUND")
        assert "SHP-0000" in r["message"]
    assert erp.actions() == []


def test_reset_restores_the_original_lot_quantities(erp):
    lots = lambda: {l.lot_id: (l.usable_qty, l.lot_status)
                    for l in data.all_rows(Lot, data.connect(erp.db_path))}
    original = lots()
    assert len(original) == 48
    erp.create_reshipment("SHP-9001", "ACC-011", "PRD-101", "LOT-NB-4420", 40, "a", False, confirm=True)
    erp.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP reviewed", confirm=True)
    assert lots() != original
    assert erp.reset_state()["ok"]
    assert lots() == original
