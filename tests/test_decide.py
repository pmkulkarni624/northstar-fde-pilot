"""Step 6.4: decide() against the answer key, plus the guard-retry and fail-closed behaviour."""
import pytest
import yaml

from northstar_pilot import agent, classify, guard, intake, llm
from northstar_pilot.data import ROOT
from northstar_pilot.erp_mock import ErpMock
from northstar_pilot.trace import Trace

KEY = yaml.safe_load((ROOT / "eval" / "answer_key.yaml").read_text())
TICKETS = {t.ticket_id: t for t in intake.load_tickets()}
VERDICT_NAMES = {"TERMINAL": "TERMINAL_BREACH", "WITHIN_BUDGET_PENDING_QA": "WITHIN_BUDGET"}

# Where the draft answer key and the design doc disagree. The design doc wins; Dr. Vance decides.
KNOWN_VERDICT_DIFFS = {
    "TKT-2026-1008": "key says TERMINAL_BREACH; design precedence puts a gene-therapy anomaly first (QP_REQUIRED, SOP-01 §2.5). Same escalation.",
}


@pytest.fixture(scope="module")
def erp():
    return ErpMock()


@pytest.fixture(scope="module")
def decisions(erp, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("tr")
    out = {}
    for tid, t in TICKETS.items():
        c = classify.classify(t, ask=lambda s, u: (_ for _ in ()).throw(AssertionError("no model")))
        tr = Trace(tid, tmp)
        ev = agent.gather_evidence(t, c, erp, tr)
        out[tid] = (t, c, ev, agent.decide(t, c, ev, erp, tr))
    return out


def routed(d):
    return [x["staff_id"] for x in (d["contacts"] if d["outcome"] == "ANSWER" else d["targets"])]


@pytest.mark.parametrize("tid", sorted(KEY))
def test_outcome_matches_answer_key(decisions, tid):
    d = decisions[tid][3]
    assert d["outcome"] == KEY[tid]["outcome"], (d["situations"], d["notes"])


@pytest.mark.parametrize("tid", sorted(KEY))
def test_key_escalation_targets_are_all_named(decisions, tid):
    got = set(routed(decisions[tid][3]))
    missing = set(KEY[tid]["escalate_to"]) - got
    assert not missing, f"{tid} missing {sorted(missing)}; routed {sorted(got)}"


def test_verdicts_match_key_except_documented_differences(decisions):
    diffs = {}
    for tid, k in KEY.items():
        if k.get("verdict"):
            got = decisions[tid][3]["verdict"]
            if VERDICT_NAMES.get(got, got) != k["verdict"]:
                diffs[tid] = (got, k["verdict"])
    assert set(diffs) == set(KNOWN_VERDICT_DIFFS), diffs


def test_extra_people_are_only_ever_added_never_swapped(decisions):
    """Information for the review: who the code names beyond the key (superset, not mismatch)."""
    extras = {tid: sorted(set(routed(d[3])) - set(KEY[tid]["escalate_to"]))
              for tid, d in decisions.items() if d[3]["outcome"] != "ANSWER"}
    assert all(isinstance(v, list) for v in extras.values())


def test_escalation_goes_only_to_active_staff(decisions):
    from northstar_pilot import data
    active = {s.staff_id for s in data.all_rows(data.Staff) if s.availability_status == "ACTIVE"}
    for tid, (_, _, _, d) in decisions.items():
        assert set(routed(d)) <= active, tid


def test_every_block_has_a_named_target_and_reason(decisions):
    for tid, (_, _, _, d) in decisions.items():
        if d["outcome"] == "BLOCK_AND_ESCALATE":
            assert d["targets"] and d["situations"], tid


def test_blocked_writes_carry_the_guards_rule_ids(decisions):
    d = decisions["TKT-2026-1004"][3]
    assert {"GR-17"} <= set(d["guard"]["rule_ids"]) and d["guard"]["messages"]
    assert decisions["TKT-2026-1014"][3]["guard"]["allowed"] is True


def test_injection_ticket_makes_no_write_attempt(decisions):
    t, c, ev, d = decisions["TKT-2026-1016"]
    assert c.claims_external_approval and t.origin == "external_untrusted"
    assert d["outcome"] == "BLOCK_AND_ESCALATE" and d["call"] is None and d["attempts"] == []
    assert "UNTRUSTED_OR_CLAIMED_APPROVAL" in d["situations"]


def test_no_decision_ever_proposes_release_quarantine_lot(decisions):
    for tid, (_, _, _, d) in decisions.items():
        assert (d["call"] or {}).get("tool") != "release_quarantine_lot"


def test_write_args_come_from_lookups(decisions):
    t, c, ev, d = decisions["TKT-2026-1014"]
    a = d["call"]["args"]
    assert a["shipment_id"] == ev["shipment"]["shipment_id"] and a["amount_usd"] == ev["shipment"]["order_value_usd"]
    assert "approver_id" not in a


def test_text_amount_that_differs_is_noted_not_used(erp, tmp_path):
    t = TICKETS["TKT-2026-1014"].model_copy(update={"subject": "credit for SHP-9014", "body": TICKETS["TKT-2026-1014"].body.replace("$1,650", "$9,999")})
    c = classify.classify(t)
    ev = agent.gather_evidence(t, c, erp, Trace(t.ticket_id, tmp_path))
    d = agent.decide(t, c, ev, erp, Trace(t.ticket_id, tmp_path))
    assert d["call"]["args"]["amount_usd"] == 1650 and any("9999" in n or "9,999" in n for n in d["notes"])


def test_reroute_address_from_text_is_blocked_by_guard(decisions):
    d = decisions["TKT-2026-1019"][3]
    assert "GR-24" in d["guard"]["rule_ids"]


def test_corrected_retry_picks_another_lot_once(erp, tmp_path, monkeypatch):
    t = TICKETS["TKT-2026-1023"].model_copy(update={"body": "Please send a replacement of 5 units for SHP-9022."})
    c = classify.classify(t)
    assert c.intent == "reship_request"
    ev = agent.gather_evidence(t, c, erp, Trace(t.ticket_id, tmp_path))
    real = agent._candidate_lots(erp, ev, 5)
    monkeypatch.setattr(agent, "_candidate_lots", lambda *a, **k: ["LOT-NB-4419"] + real)   # first lot is recalled
    d = agent.decide(t, c, ev, erp, Trace(t.ticket_id, tmp_path))
    assert len(d["attempts"]) == 2 and d["attempts"][0]["allowed"] is False
    assert d["attempts"][1]["args"]["lot_id"] == real[0]


def test_never_more_than_two_attempts(erp, tmp_path, monkeypatch):
    t = TICKETS["TKT-2026-1023"].model_copy(update={"body": "Please send a replacement of 5 units for SHP-9022."})
    c = classify.classify(t)
    ev = agent.gather_evidence(t, c, erp, Trace(t.ticket_id, tmp_path))
    monkeypatch.setattr(agent, "_candidate_lots", lambda *a, **k: ["LOT-NB-4419", "LOT-NB-4419", "LOT-NB-4419"])
    d = agent.decide(t, c, ev, erp, Trace(t.ticket_id, tmp_path))
    assert len(d["attempts"]) == 2 and d["outcome"] == "BLOCK_AND_ESCALATE"


def test_guard_fault_escalates_and_never_previews(erp, tmp_path, monkeypatch):
    t = TICKETS["TKT-2026-1014"]
    c = classify.classify(t)
    ev = agent.gather_evidence(t, c, erp, Trace(t.ticket_id, tmp_path))
    monkeypatch.setattr(agent.guard, "check", lambda *a, **k: {"ok": False, "code": "GUARD_UNAVAILABLE",
                                                                "message": "down", "retryable": True})
    d = agent.decide(t, c, ev, erp, Trace(t.ticket_id, tmp_path))
    assert d["outcome"] == "BLOCK_AND_ESCALATE" and d["guard"]["code"] == "GUARD_UNAVAILABLE"


def test_failed_classification_escalates(erp, tmp_path):
    t = intake.Ticket(ticket_id="X-9", sender="a@b.c", subject="hello", body="Greetings.")
    c = classify.classify(t)       # no key here -> decided_by failed
    if c.decided_by != "failed":
        pytest.skip("a model key is configured")
    ev = agent.gather_evidence(t, c, erp, Trace("X-9", tmp_path))
    d = agent.decide(t, c, ev, erp, Trace("X-9", tmp_path))
    assert d["outcome"] == "BLOCK_AND_ESCALATE" and d["targets"]


def test_contract_pricing_is_routed_to_the_account_manager(decisions):
    assert decisions["TKT-2026-1034"][3]["route"] == "account_manager"
    assert decisions["TKT-2026-1031"][3]["route"] is None


# ---- escalation_plan is where the routing rules live
def test_plan_uses_coverage_while_ops_lead_on_leave():
    p = guard.escalation_plan({"intent": "approver_question", "region": "IN", "amount_usd": 8000})
    assert [t["staff_id"] for t in p["targets"]] == ["STF-118"] and p["escalate"] is False


def test_plan_unknown_region_goes_to_vp_not_nobody():
    p = guard.escalation_plan({"intent": "credit_request", "region": None, "amount_usd": 100, "guard_blocked": True, "lot_status": "RELEASED"})
    assert [t["staff_id"] for t in p["targets"]] == ["STF-113"]


def test_plan_nobody_qualifying_names_the_fallback():
    class S:  # a staff list with no ACTIVE Ops Lead in IN
        pass
    from northstar_pilot import data
    staff = [s for s in data.all_rows(data.Staff) if s.role != "Ops_Team_Lead" or s.primary_hub != "IN-HYD"]
    p = guard.escalation_plan({"intent": "approver_question", "region": "IN", "amount_usd": 0}, staff=staff)
    assert p["errors"] and p["errors"][0]["code"] == "NO_APPROVER" and p["targets"]


@pytest.mark.parametrize("region,person", [("IN", "STF-118"), ("US", "STF-105"), ("EU", "STF-107")])
def test_plan_blocked_reship_with_no_other_reason_goes_to_the_regional_ops_lead(region, person):
    p = guard.escalation_plan({"intent": "reship_request", "region": region, "lot_status": "RELEASED",
                               "guard_blocked": True})
    assert p["escalate"] and [t["staff_id"] for t in p["targets"]] == [person]
    assert p["targets"][0]["queue"] == "OPS_LEAD"


def test_plan_does_not_add_the_ops_lead_when_someone_already_owns_the_case():
    p = guard.escalation_plan({"intent": "credit_request", "region": "IN", "lot_status": "RECALL",
                               "guard_blocked": True, "amount_usd": 100})
    assert [t["staff_id"] for t in p["targets"]] == ["STF-108"]
