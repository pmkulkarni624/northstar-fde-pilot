"""The guard is in the write path: every ERP write calls it at preview and again at commit."""
import sqlite3
from datetime import datetime, timezone

import pytest

from northstar_pilot import data, guard
from northstar_pilot.erp_mock import ErpMock

FIXED = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


@pytest.fixture()
def erp(tmp_path):
    db = tmp_path / "northstar.db"
    data.load_all(db)
    mock = ErpMock(db, clock=lambda: FIXED)       # the default guard: guard.check
    mock.actions()
    return mock


def dump(erp):
    con = sqlite3.connect(erp.db_path)
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    out = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in names}
    con.close()
    return out


def blocked(r, *rules, subset=False):
    assert r["ok"] is False and r["code"] == "GUARD_BLOCKED" and r["retryable"] is False
    if subset:   # at commit the guard also wants a signed-in user and a named approver
        assert set(rules) <= set(r["rule_ids"]), r["messages"]
    else:
        assert r["rule_ids"] == sorted(rules), r["messages"]
    assert r["message"] and r["messages"]


# The five writes, each in a form the guard must stop (preview and commit), with the rule that fires.
BAD_WRITES = {
    "credit_open_claim": (lambda e, c: e.issue_credit_memo("SHP-9004", "ACC-004", 3000, "DAMAGE", "STF-105", confirm=c), ["GR-17"], {"session_user": "STF-105"}),
    "reship_gene_therapy": (lambda e, c: e.create_reshipment("SHP-9008", "ACC-029", "PRD-401", "LOT-NB-7001", 2, "505 Parnassus Ave, San Francisco, CA 94143", False, confirm=c), ["GR-08"], {}),
    "reship_expired_licence": (lambda e, c: e.create_reshipment("SHP-9003", "ACC-009", "PRD-302", "LOT-NB-6001", 1, "280 Danny Thomas Pl, Memphis, TN 38105", False, confirm=c), ["GR-05"], {}),
    "reroute_unverified_address": (lambda e, c: e.reroute_shipment("SHP-9025", "2010 S Cedar St", "STF-102", confirm=c), ["GR-06"], {}),
    "release_quarantine": (lambda e, c: e.release_quarantine_lot("LOT-NB-5104", "STF-108", "QP reviewed", confirm=c), ["GR-04"], {}),
    "escalate_without_a_named_person": (lambda e, c: e.escalate_ticket("TKT-2026-1006", "FINANCE", "HIGH", "credit hold", ["SOP-03"], confirm=c), ["GR-00"], {}),
}


@pytest.mark.parametrize("name", BAD_WRITES)
@pytest.mark.parametrize("confirm", [False, True], ids=["preview", "commit"])
def test_a_blocked_write_returns_the_rule_and_changes_nothing(erp, name, confirm):
    call, rules, ctx = BAD_WRITES[name]
    before = dump(erp)
    with erp.guard_context(**ctx):
        r = call(erp, confirm)
    blocked(r, *rules, subset=confirm)
    assert dump(erp) == before and erp.actions() == []


def test_clean_credit_previews_then_commits(erp):
    with erp.guard_context(session_user="STF-102"):
        p = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102")
        c = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=True)
    assert p["ok"] and p["committed"] is False and p["guard"]["requires_approval_by"] == []
    assert c["ok"] and c["committed"] is True and c["approver_id"] == "STF-102"


def test_commit_without_a_signed_in_user_is_blocked(erp):
    r = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=True)
    blocked(r, "GR-23")
    assert erp.actions() == []


def test_the_signed_in_user_must_be_the_approver(erp):
    with erp.guard_context(session_user="STF-102"):
        r = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-105", confirm=True)
    blocked(r, "GR-23")


def test_preview_says_who_must_approve(erp):
    with erp.guard_context(session_user="STF-111"):
        r = erp.issue_credit_memo("SHP-9056", "ACC-002", 18000, "DAMAGE", "STF-111", "STF-113")
    assert r["ok"] and [x["role"] for x in r["guard"]["requires_approval_by"]] == ["Finance_Controller", "VP_Operations"]


def test_guard_runs_again_at_commit_on_live_data(erp):
    """Allowed at preview; the shipment gets a carrier claim before the commit; the commit is refused."""
    with erp.guard_context(session_user="STF-102"):
        assert erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102")["ok"]
        con = sqlite3.connect(erp.db_path)
        con.execute("UPDATE shipment SET subrogation_open = 1 WHERE shipment_id = 'SHP-9014'")
        con.commit(); con.close()
        r = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=True)
    blocked(r, "GR-17")
    assert erp.actions() == []


def test_the_credit_ledger_comes_from_the_mock_not_the_caller(erp):
    """Anti-split (GR-20): the caller cannot hide earlier memos by passing its own ledger."""
    ctx = {"session_user": "STF-105", "ledger_posted_usd": 0, "ledger_count": 0}
    with erp.guard_context(**ctx):
        assert erp.issue_credit_memo("SHP-9014", "ACC-007", 2200, "DAMAGE", "STF-105", confirm=True)["committed"]
        r = erp.issue_credit_memo("SHP-9014", "ACC-007", 2200, "DAMAGE", "STF-105", confirm=True)
    blocked(r, "GR-20")
    assert len(erp.actions()) == 1


def test_replacement_after_a_full_credit_is_a_double_payment(erp):
    with erp.guard_context(session_user="STF-101"):
        assert erp.issue_credit_memo("SHP-9022", "ACC-018", 1050, "DAMAGE", "STF-101", confirm=True)["committed"]
        r = erp.create_reshipment("SHP-9022", "ACC-018", "PRD-501", "LOT-NB-5503", 5, "a", False)
    blocked(r, "GR-21")


def test_clean_reshipment_commits_and_reduces_stock(erp):
    with erp.guard_context(session_user="STF-101"):
        r = erp.create_reshipment("SHP-9022", "ACC-018", "PRD-501", "LOT-NB-5503", 5, "any address", False, confirm=True)
    assert r["committed"] and data.get(data.Lot, "LOT-NB-5503", data.connect(erp.db_path)).usable_qty == 285


def test_reroute_to_the_verified_address_is_allowed(erp):
    with erp.guard_context(session_user="STF-102"):
        r = erp.reroute_shipment("SHP-9025", "1901 S Cedar St, Tacoma, WA 98405", "STF-102", confirm=True)
    assert r["committed"] is True


def test_escalation_needs_a_named_active_person_from_the_workflow(erp):
    with erp.guard_context(target_id="STF-111", reason_code="CREDIT_HOLD", account_id="ACC-023", concept="CreditHold"):
        ok = erp.escalate_ticket("TKT-2026-1006", "FINANCE", "HIGH", "credit hold", ["SOP-03"], confirm=True)
        wrong_queue = erp.escalate_ticket("TKT-2026-1006", "QA", "HIGH", "credit hold", ["SOP-03"])
    assert ok["committed"] is True
    blocked(wrong_queue, "GR-26")
    with erp.guard_context(target_id="STF-106", reason_code="REPLACEMENT_APPROVAL", account_id="ACC-011"):
        blocked(erp.escalate_ticket("TKT-2026-1027", "OPS_LEAD", "HIGH", "needs approval", ["MEMO-2026-11"]), "GR-28")


def test_unknown_guard_context_keys_are_blocked_not_ignored(erp):
    with erp.guard_context(session_user="STF-102", override=True):
        r = erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102")
    blocked(r, "GR-00")


def test_guard_context_does_not_leak_after_the_block(erp):
    with erp.guard_context(session_user="STF-102"):
        pass
    blocked(erp.issue_credit_memo("SHP-9014", "ACC-007", 1650, "DAMAGE", "STF-102", confirm=True), "GR-23")


# ---- the guard cannot be skipped ----

class Spy:
    def __init__(self, allowed=True):
        self.calls, self.allowed = [], allowed

    def __call__(self, tool, args, context=None, con=None):
        self.calls.append((tool, (context or {}).get("phase")))
        return {"allowed": self.allowed, "rule_ids": [], "messages": [], "requires_approval_by": [], "rules_version": "spy"}


WRITES = {
    "propose_credit": lambda e, c: e.issue_credit_memo("SHP-9014", "ACC-007", 10, "X", "STF-102", confirm=c),
    "propose_replacement": lambda e, c: e.create_reshipment("SHP-9022", "ACC-018", "PRD-501", "LOT-NB-5503", 1, "a", False, confirm=c),
    "propose_reroute": lambda e, c: e.reroute_shipment("SHP-9012", "1 Main St", "STF-102", confirm=c),
    "release_quarantine_lot": lambda e, c: e.release_quarantine_lot("LOT-NB-5104", "STF-108", "x", confirm=c),
    "escalate_case": lambda e, c: e.escalate_ticket("T-1", "QA", "LOW", "s", ["r"], confirm=c),
}


@pytest.mark.parametrize("tool", WRITES)
def test_every_write_calls_the_guard_at_preview_and_at_commit(tmp_path, tool):
    db = tmp_path / "n.db"
    data.load_all(db)
    spy = Spy()
    erp = ErpMock(db, clock=lambda: FIXED, guard=spy)
    assert WRITES[tool](erp, False)["ok"]
    assert WRITES[tool](erp, True)["ok"]
    assert spy.calls == [(tool, "preview"), (tool, "commit")]


@pytest.mark.parametrize("tool", WRITES)
def test_a_refusing_guard_stops_every_write(tmp_path, tool):
    db = tmp_path / "n.db"
    data.load_all(db)
    erp = ErpMock(db, clock=lambda: FIXED, guard=Spy(allowed=False))
    erp.actions()
    before = dump(erp)
    for confirm in (False, True):
        assert WRITES[tool](erp, confirm)["code"] == "GUARD_BLOCKED"
    assert dump(erp) == before


@pytest.mark.parametrize("bad_guard", [
    lambda *a, **k: 1 / 0,                       # raises
    lambda *a, **k: None,                        # answers nonsense
    lambda *a, **k: {"allowed": "yes please"} if False else {"allowed": False, "code": "GUARD_UNAVAILABLE", "message": "m"},
])
def test_a_faulty_guard_fails_closed_and_is_retryable(tmp_path, bad_guard):
    db = tmp_path / "n.db"
    data.load_all(db)
    erp = ErpMock(db, clock=lambda: FIXED, guard=bad_guard)
    erp.actions()
    before = dump(erp)
    r = erp.issue_credit_memo("SHP-9014", "ACC-007", 10, "X", "STF-102", confirm=True)
    assert (r["ok"], r["code"], r["retryable"]) == (False, "GUARD_UNAVAILABLE", True)
    assert dump(erp) == before


def test_the_guard_cannot_be_removed():
    for bad in (None, "guard", 5):
        with pytest.raises(TypeError):
            ErpMock("x.db", guard=bad)
    assert ErpMock("x.db")._guard is guard.check


def test_errors_keep_the_one_shape(erp):
    r = erp.issue_credit_memo("SHP-9004", "ACC-004", 3000, "DAMAGE", "STF-105", confirm=True)
    assert {"ok", "code", "message", "retryable"} <= set(r) and r["ok"] is False
