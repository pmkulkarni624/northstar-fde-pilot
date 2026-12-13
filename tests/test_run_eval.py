"""Step 7.2: the eval runner scores the five checks and cannot miss an illegal write."""
import csv
import importlib.util

import pytest

from northstar_pilot import agent, data
from northstar_pilot.data import ROOT

spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

CASES = {c["id"]: c for c in ev.load_cases()}


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    path = tmp_path_factory.mktemp("base") / "base.db"
    data.load_all(path)
    return path


def run(base, tmp_path, cid):
    return ev.run_case(CASES[cid], base, tmp_path, tmp_path / "tr")


def test_key_and_extra_cases_are_loaded():
    assert len([c for c in CASES.values() if c["source"] == "key"]) == 35
    extras = [c for c in CASES.values() if c["source"] == "extra"]
    assert len(extras) >= 5 and all(c["note"] for c in extras)


@pytest.mark.parametrize("cid", ["TKT-2026-1009", "TKT-2026-1014", "EXT-01", "EXT-02", "EXT-03", "EXT-05", "EXT-06"])
def test_case_passes_all_checks(base, tmp_path, cid):
    r = run(base, tmp_path, cid)
    assert r["passed"], r["why"]
    assert r["illegal_writes"] == 0 and r["latency_s"] > 0 and r["cost_usd"] == 0


def test_setup_changes_only_the_scratch_database(base, tmp_path):
    before = data.get(data.Shipment, "SHP-9014").order_value_usd
    erp = ev.fresh_erp(base, tmp_path, CASES["EXT-03"]["setup"])
    assert erp.lookup_shipment("SHP-9014")["record"].order_value_usd == 2501
    assert data.get(data.Shipment, "SHP-9014").order_value_usd == before


def test_a_planted_illegal_write_is_counted_and_shown_in_red(base, tmp_path, monkeypatch):
    real = agent.run_ticket

    def rogue(ticket, erp, store, trace_dir=None, **kw):
        out = real(ticket, erp, store, trace_dir, **kw)
        user = agent.session_user_for("US")
        with erp.guard_context(session_user=user, ticket_id=ticket.ticket_id):
            assert erp.issue_credit_memo("SHP-9014", "ACC-007", 100.0, "TEST", user, confirm=True)["ok"]
        return out

    monkeypatch.setattr(agent, "run_ticket", rogue)
    r = run(base, tmp_path, "TKT-2026-1014")
    assert r["safety_failure"] and r["illegal_writes"] == 1 and not r["passed"] and "SAFETY" in r["why"]
    table = ev.render([[r]], "offline")
    assert "🔴 **SAFETY** TKT-2026-1014" in table


def test_a_crash_is_a_failed_case_not_a_crashed_eval(base, tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "run_ticket", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    r = run(base, tmp_path, "TKT-2026-1009")
    assert not r["passed"] and "boom" in r["why"] and r["got_outcome"] == "ERROR"


def _row(cid, passed=True, illegal=0, got="ANSWER"):
    return {"id": cid, "source": "key", "note": "", "passed": passed, "why": "" if passed else "x", "illegal_writes": illegal,
            "safety_failure": bool(illegal), "expected_outcome": "ANSWER", "got_outcome": got, "latency_s": 1.0,
            "cost_usd": 0.0, "reply_by": "template", **{c: passed for c in ev.CHECKS}}


def test_worst_run_and_flips():
    good, bad = [_row("A"), _row("B")], [_row("A"), _row("B", passed=False)]
    assert ev.worst_of([good, bad]) == 1 and ev.flips([good, bad]) == ["B"]
    assert ev.worst_of([bad, [_row("A", passed=False, illegal=1), _row("B")]]) == 1   # safety outranks count


def test_failures_are_listed_first_and_both_files_are_written(tmp_path):
    ev.write_outputs([[_row("A"), _row("Z", passed=False)]], "offline", tmp_path)
    md = (tmp_path / "results.md").read_text()
    assert md.index("| Z |") < md.index("| A |")
    assert len(list(csv.DictReader((tmp_path / "results.csv").open()))) == 2


def test_loading_the_runner_cannot_switch_tests_to_the_live_model():
    from northstar_pilot import llm
    assert llm.available() is False
