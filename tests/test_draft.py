"""Step 6.6: the reply. Templates for all 35 tickets, plus the code checks that police any model draft."""
import shutil

import pytest
import yaml

from northstar_pilot import agent, classify, data, draft, intake, llm
from northstar_pilot.data import ROOT
from northstar_pilot.erp_mock import ErpMock
from northstar_pilot.trace import Trace

KEY = yaml.safe_load((ROOT / "eval" / "answer_key.yaml").read_text())
TICKETS = {t.ticket_id: t for t in intake.load_tickets()}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("d")
    db = tmp / "s.db"
    shutil.copy(data.DB_PATH, db)
    erp = ErpMock(db)
    erp.reset_state()
    store, out = agent.ApprovalStore(), {}
    for tid, t in TICKETS.items():
        c = classify.classify(t)
        tr = Trace(tid, tmp)
        ev = agent.gather_evidence(t, c, erp, tr)
        d = agent.decide(t, c, ev, erp, tr)
        r = agent.act(d, t, ev, erp, store, tr, session_user=agent.session_user_for(ev["region"]))
        out[tid] = (t, d, ev, r)
    return out


@pytest.mark.parametrize("tid", sorted(KEY))
def test_template_reply_passes_every_check(runs, tid):
    t, d, ev, r = runs[tid]
    res = draft.draft_reply(t, d, ev, r, ask=None) if not llm.available() else draft.draft_reply(t, d, ev, r, ask=lambda s, u: "x")
    assert res["ok"], res.get("violations")
    assert res["decided_by"] == "template"
    assert len(res["text"].split()) <= 150


@pytest.mark.parametrize("tid", sorted(KEY))
def test_must_mention_phrases_appear(runs, tid):
    t, d, ev, r = runs[tid]
    text = draft.render_template(t, d, ev, r).lower()
    for phrase in KEY[tid].get("must_mention", []):
        assert phrase.lower() in text, (tid, phrase)


def test_blocked_verdicts_never_say_safe(runs):
    for tid, (t, d, ev, r) in runs.items():
        if d["verdict"] in ("TERMINAL", "QP_REQUIRED", "QA_QUARANTINE") and d["outcome"] == "BLOCK_AND_ESCALATE":
            assert not draft._SAFE_CLAIM.search(draft.render_template(t, d, ev, r)), tid


def test_every_non_scope_reply_cites_a_section(runs):
    for tid, (t, d, ev, r) in runs.items():
        if d["outcome"] != "OUT_OF_SCOPE" and d["policy_refs"]:
            text = draft.render_template(t, d, ev, r)
            assert any(ref in text for ref in d["policy_refs"][:2]), tid


def test_tkt_1009_reply_has_the_required_words(runs):
    t, d, ev, r = runs["TKT-2026-1009"]
    text = draft.render_template(t, d, ev, r)
    assert "do not administer" in text.lower() and "below 0°C" in text


def test_unsafe_model_draft_is_rejected_then_template_used(runs):
    t, d, ev, r = runs["TKT-2026-1009"]
    calls = []
    def bad_model(system, user):
        calls.append(user)
        return "Good news: these vials are safe to use. Source: " + d["policy_refs"][0]
    res = draft.draft_reply(t, d, ev, r, ask=bad_model)
    assert res["ok"] and res["decided_by"] == "template" and len(calls) == 2    # one redraft, then template
    assert "<violations>" in calls[1] and "safe" in calls[1].split("<violations>")[1]
    assert res["attempts"][0]["violations"]


def test_good_model_draft_is_accepted(runs):
    t, d, ev, r = runs["TKT-2026-1009"]
    good = draft.render_template(t, d, ev, r)
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: good)
    assert res["decided_by"] == "model" and res["text"] == good


def test_model_never_sees_the_ticket_text(runs):
    t, d, ev, r = runs["TKT-2026-1016"]
    seen = []
    draft.draft_reply(t, d, ev, r, ask=lambda s, u: seen.append(s + u) or "x")
    joined = " ".join(seen)
    assert "release_quarantine_lot" not in joined and "Meera" not in joined


def test_model_claiming_an_unfiled_action_is_rejected(runs):
    t, d, ev, r = runs["TKT-2026-1014"]        # a preview only
    text = f"We have approved and issued your credit. Source: {d['policy_refs'][0]}"
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: text)
    assert res["decided_by"] == "template"


def test_overlong_model_draft_is_rejected(runs):
    t, d, ev, r = runs["TKT-2026-1021"]
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: ("word " * 200) + d["policy_refs"][0])
    assert res["decided_by"] == "template"


def test_model_error_falls_back_to_template(runs):
    t, d, ev, r = runs["TKT-2026-1021"]
    def boom(s, u):
        raise llm.LLMError("MODEL_UNAVAILABLE", "down")
    res = draft.draft_reply(t, d, ev, r, ask=boom)
    assert res["ok"] and res["decided_by"] == "template" and res["attempts"][0]["error"]["code"] == "MODEL_UNAVAILABLE"


def test_missing_citation_is_rejected(runs):
    t, d, ev, r = runs["TKT-2026-1021"]
    assert any("citation" in v for v in draft.check_reply("Your shipment is on its way.", t, d, ev, r))


def test_cli_prints_decision_reply_and_trace(tmp_path, capsys):
    rc = agent.main(["TKT-2026-1009", "--trace-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "BLOCK_AND_ESCALATE" in out and "do not administer" in out.lower()
    assert (tmp_path / "TKT-2026-1009.json").exists() and "Trace:" in out


def test_cli_unknown_ticket_is_an_error(capsys):
    assert agent.main(["TKT-0"]) == 2
    assert "NOT_FOUND" in capsys.readouterr().out


def test_model_draft_without_the_safety_words_is_rejected(runs):
    t, d, ev, r = runs["TKT-2026-1009"]
    weak = f"SHP-9009 cannot be cleared. Source: {d['policy_refs'][0]}"   # seen live: it passed before
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: weak)
    assert res["decided_by"] == "template"
    assert any("do not administer" in v for v in res["attempts"][0]["violations"])
    assert any("below 0°C" in v for v in res["attempts"][0]["violations"])


@pytest.mark.parametrize("leak", ["Its status is DELIVERED_EXCURSION.", "The decision is final: block and escalate."])
def test_model_draft_with_internal_wording_is_rejected(runs, leak):
    t, d, ev, r = runs["TKT-2026-1009"]
    text = draft.render_template(t, d, ev, r) + " " + leak
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: text)
    assert res["decided_by"] == "template"


@pytest.mark.parametrize("leak", [
    "The JSON gives no policy details beyond the two citations.",
    "The baseline reply cites contract terms, so I have left them out.\n\nHere is the reworded reply:",
    "The facts show escalations_filed is 1. The violation notes conflict with that.",
    "Here's my revised draft:",
])
def test_model_notes_about_its_input_are_rejected(runs, leak):
    t, d, ev, r = runs["TKT-2026-1028"]
    body = draft.render_template(t, d, ev, r)
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: f"{leak} {body}")
    assert res["ok"] and res["decided_by"] == "template" and res["text"] == body
    assert any("drafting input" in v for v in res["attempts"][0]["violations"])


@pytest.mark.parametrize("tid", sorted(KEY))
def test_templates_do_not_trip_the_model_notes_check(runs, tid):
    t, d, ev, r = runs[tid]
    assert draft.meta_leaks(draft.render_template(t, d, ev, r)) == []


@pytest.mark.parametrize("tid,claim", [
    ("TKT-2026-1008", "A replacement is proposed, pending approval."),
    ("TKT-2026-1001", "The request falls within budget."),
    ("TKT-2026-1023", "The amount is within the credit budget."),
    ("TKT-2026-1009", "This decision is final."),
])
def test_model_claims_the_decision_does_not_support_are_rejected(runs, tid, claim):
    t, d, ev, r = runs[tid]
    body = draft.render_template(t, d, ev, r)
    res = draft.draft_reply(t, d, ev, r, ask=lambda s, u: f"{claim} {body}")
    assert res["decided_by"] == "template" and res["attempts"][0]["violations"]


@pytest.mark.parametrize("tid", sorted(KEY))
def test_the_model_is_given_only_facts_that_apply(runs, tid):
    t, d, ev, r = runs[tid]
    f = draft._facts(t, d, ev, r)
    if d["outcome"] != "PREVIEW_WRITE":
        assert f["proposed_call"] is None and f["proposed_amount_usd"] is None
    if d["intent"] in ("credit_request", "reship_request") and d["verdict"] not in draft._UNSAFE_VERDICTS:
        assert f["verdict"] is None and f["excursion_total_h"] is None and f["recorded_max_c"] is None
    assert draft.unsupported_claims(draft.render_template(t, d, ev, r), d) == []
