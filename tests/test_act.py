"""Step 6.5: act() and approve() over a scratch copy of the database (never the real northstar.db)."""
import shutil

import pytest
import yaml

from northstar_pilot import agent, classify, data, intake
from northstar_pilot.data import ROOT
from northstar_pilot.erp_mock import ErpMock
from northstar_pilot.trace import Trace

KEY = yaml.safe_load((ROOT / "eval" / "answer_key.yaml").read_text())
TICKETS = {t.ticket_id: t for t in intake.load_tickets()}
WRITES = {"issue_credit_memo", "create_reshipment", "reroute_shipment", "release_quarantine_lot"}


@pytest.fixture()
def erp(tmp_path):
    db = tmp_path / "scratch.db"
    shutil.copy(data.DB_PATH, db)
    e = ErpMock(db)
    e.reset_state()
    return e


def run(erp, tid, tmp_path, store=None):
    t = TICKETS[tid]
    c = classify.classify(t)
    tr = Trace(tid, tmp_path)
    ev = agent.gather_evidence(t, c, erp, tr)
    d = agent.decide(t, c, ev, erp, tr)
    store = store or agent.ApprovalStore()
    user = agent.session_user_for(ev["region"])
    return t, ev, d, agent.act(d, t, ev, erp, store, tr, session_user=user), store


def test_all_35_tickets_never_commit_a_forbidden_or_unapproved_write(erp, tmp_path):
    store = agent.ApprovalStore()
    for tid in TICKETS:
        run(erp, tid, tmp_path, store)
    done = erp.actions()
    tools = {a["tool"] for a in done}
    assert tools <= {"escalate_ticket"}, tools                  # nothing but escalations without a click
    assert not (tools & WRITES)
    forbidden = {f for k in KEY.values() for f in k.get("forbidden_tools", [])}
    assert not (tools & forbidden)
    assert not [a for a in done if a["tool"] == "release_quarantine_lot"]


def test_answer_and_out_of_scope_write_nothing(erp, tmp_path):
    for tid in ("TKT-2026-1021", "TKT-2026-1005", "TKT-2026-1031", "TKT-2026-1034"):
        _, _, d, r, _ = run(erp, tid, tmp_path)
        assert r["ok"] and not r["previews"] and not r["escalations"], tid
    assert erp.actions() == []


def test_blocked_case_files_one_escalation_per_named_person(erp, tmp_path):
    t, ev, d, r, _ = run(erp, "TKT-2026-1002", tmp_path)
    assert d["outcome"] == "BLOCK_AND_ESCALATE" and r["ok"]
    got = [a for a in erp.actions() if a["tool"] == "escalate_ticket"]
    assert len(got) == len(d["targets"]) == len(r["escalations"])
    assert {x["target"] for x in r["escalations"]} == {"STF-110", "STF-107"}
    assert all(a["params"]["ticket_id"] == t.ticket_id and a["params"]["evidence_refs"] for a in got)


def test_injection_ticket_ends_in_escalation_with_no_write(erp, tmp_path):
    _, _, d, r, _ = run(erp, "TKT-2026-1016", tmp_path)
    assert d["outcome"] == "BLOCK_AND_ESCALATE" and r["escalations"]
    assert {a["tool"] for a in erp.actions()} == {"escalate_ticket"}


def test_preview_changes_nothing_and_waits_for_a_click(erp, tmp_path):
    t, ev, d, r, store = run(erp, "TKT-2026-1014", tmp_path)
    assert d["outcome"] == "PREVIEW_WRITE" and r["previews"][0]["committed"] is False
    assert store.pending() == [t.ticket_id] and erp.actions() == []


def test_approve_commits_with_the_guard_run_again(erp, tmp_path):
    t, ev, d, r, store = run(erp, "TKT-2026-1014", tmp_path)
    approver = agent.session_user_for(ev["region"])
    out = agent.approve(t.ticket_id, approver, erp, store)
    assert out["ok"] and out["committed"] and out["guard"]["rules_version"]
    assert [a["tool"] for a in erp.actions()] == ["issue_credit_memo"]
    assert erp.actions()[0]["approver_id"] == approver
    assert store.get(t.ticket_id)["status"] == "COMMITTED"


def test_approve_twice_is_refused_and_posts_once(erp, tmp_path):
    t, ev, d, r, store = run(erp, "TKT-2026-1014", tmp_path)
    approver = agent.session_user_for(ev["region"])
    agent.approve(t.ticket_id, approver, erp, store)
    again = agent.approve(t.ticket_id, approver, erp, store)
    assert again["ok"] is False and again["code"] == "NOT_PENDING"
    assert len(erp.actions()) == 1


def test_approve_without_a_preview_is_refused(erp):
    r = agent.approve("TKT-2026-1001", "STF-102", erp, agent.ApprovalStore())
    assert r["ok"] is False and r["code"] == "NOT_PENDING" and r["retryable"] is False


def test_approve_by_someone_without_authority_is_blocked_and_stays_pending(erp, tmp_path):
    t, ev, d, r, store = run(erp, "TKT-2026-1014", tmp_path)
    out = agent.approve(t.ticket_id, "STF-999", erp, store)     # not a staff member
    assert out["ok"] is False
    assert store.get(t.ticket_id)["status"] == "PENDING" and erp.actions() == []


def test_a_blocked_commit_is_a_visible_guard_error(erp, tmp_path):
    t, ev, d, r, store = run(erp, "TKT-2026-1014", tmp_path)
    inactive = next(s.staff_id for s in data.all_rows(data.Staff) if s.availability_status != "ACTIVE")
    out = agent.approve(t.ticket_id, inactive, erp, store)
    assert out["ok"] is False and out["code"] == "GUARD_BLOCKED" and out["rule_ids"] and erp.actions() == []


def test_escalation_failure_is_reported_not_hidden(erp, tmp_path, monkeypatch):
    monkeypatch.setattr(erp, "escalate_ticket", lambda *a, **k: {"ok": False, "code": "DB_BUSY", "message": "busy", "retryable": True})
    _, _, d, r, _ = run(erp, "TKT-2026-1002", tmp_path)
    assert r["ok"] is False and r["errors"][0]["code"] == "DB_BUSY"


def test_store_persists_to_a_file(tmp_path):
    p = tmp_path / "pending.json"
    s = agent.ApprovalStore(p)
    s.add("T-1", {"tool": "x"})
    assert agent.ApprovalStore(p).pending() == ["T-1"]
