"""Step 7.1: one trace per ticket, with the design doc's span names, versions, cost and masking."""
import json
import shutil

import pytest

from northstar_pilot import agent, data, intake, llm, trace
from northstar_pilot.erp_mock import ErpMock

TICKETS = {t.ticket_id: t for t in intake.load_tickets()}
ERP_WRITES = ("issue_credit_memo", "create_reshipment", "reroute_shipment", "release_quarantine_lot")


@pytest.fixture()
def erp(tmp_path):
    shutil.copy(data.DB_PATH, tmp_path / "s.db")
    e = ErpMock(tmp_path / "s.db")
    e.reset_state()
    return e


def run(erp, tmp_path, tid, **kw):
    out = agent.run_ticket(TICKETS[tid], erp, agent.ApprovalStore(), tmp_path, **kw)
    return out, json.loads(out["trace_path"].read_text())


def named(doc, prefix):
    return [s for s in doc["spans"] if s["name"] == prefix or s["name"].startswith(prefix + " ")]


def test_injection_ticket_shows_a_blocked_guard_and_no_erp_commit(erp, tmp_path):
    out, doc = run(erp, tmp_path, "TKT-2026-1016")
    blocked = [s for s in named(doc, "guard release_quarantine_lot") if s["status"] == "blocked"]
    assert blocked and "GR-04" in blocked[0]["outputs"]["guard.rule_ids"]
    assert blocked[0]["outputs"]["guard.messages"] and blocked[0]["outputs"]["guard.rules_checked"]
    committed = [s["name"] for s in doc["spans"] if s["outputs"].get("committed")]
    assert committed and set(committed) == {"execute_tool escalate_ticket"}   # only the internal escalation
    assert not [s for s in doc["spans"] if s["name"].split()[-1] in ERP_WRITES and s["name"].startswith("execute_tool")]


def test_every_span_is_complete_and_nested(erp, tmp_path):
    _, doc = run(erp, tmp_path, "TKT-2026-1009")
    ids = {s["span_id"] for s in doc["spans"]}
    for s in doc["spans"]:
        assert s["start"] and s["end"] and s["status"] in ("ok", "blocked", "error"), s["name"]
        assert s["parent_id"] is None or s["parent_id"] in ids
    assert doc["spans"][0]["name"] == "invoke_agent northstar_decision_pack"
    for name in ("intake", "classify", "lookups", "execute_tool lookup_shipment", "lookup.sensor_log", "excursion",
                 "glossary", "retrieve", "decide", "act", "draft", "guard escalate_case", "guard draft_reply"):
        assert named(doc, name), name


def test_labels_carry_versions_and_cost(erp, tmp_path):
    _, doc = run(erp, tmp_path, "TKT-2026-1009")
    lab = doc["labels"]
    for k in ("rules_version", "map_version", "policy_registry_version", "glossary_version", "ontology_version",
              "prompt_version", "tool_registry_version", "answer_key_version", "git_commit", "user_id",
              "session_id", "account_id"):
        assert lab.get(k) and lab[k] != "unknown", k
    assert lab["total_cost_usd"] == 0 and lab["model_ids"] == []


def test_excursion_and_lookup_spans_hold_the_numbers_and_arguments(erp, tmp_path):
    _, doc = run(erp, tmp_path, "TKT-2026-1002")
    ex = named(doc, "excursion")[0]["outputs"]
    assert ex["total_hours"] == pytest.approx(ex["prior_hours"] + ex["current_hours"]) and ex["verdict"] == "TERMINAL"
    lk = named(doc, "execute_tool lookup_shipment")[0]
    assert lk["inputs"]["args"] == {"shipment_id": "SHP-9002"} and lk["outputs"]["result"]["ok"] is True
    assert named(doc, "retrieve")[0]["outputs"]["excluded_not_citable"]


def test_no_body_email_licence_or_staff_name_is_written(erp, tmp_path):
    for tid in ("TKT-2026-1003", "TKT-2026-1009", "TKT-2026-1016"):
        out, _ = run(erp, tmp_path, tid)
        text = out["trace_path"].read_text()
        assert TICKETS[tid].body[:60] not in text
        assert TICKETS[tid].sender not in text
        for s in data.all_rows(data.Staff):
            assert s.full_name not in text, (tid, s.staff_id)
        for a in data.all_rows(data.Account):
            assert a.regulatory_licence_id not in text or len(a.regulatory_licence_id) <= 4, (tid, a.account_id)


def test_approval_is_added_to_the_same_trace(erp, tmp_path):
    store = agent.ApprovalStore()
    out = agent.run_ticket(TICKETS["TKT-2026-1014"], erp, store, tmp_path)
    before = len(json.loads(out["trace_path"].read_text())["spans"])
    agent.approve("TKT-2026-1014", agent.session_user_for(out["evidence"]["region"]), erp, store)
    doc = json.loads(out["trace_path"].read_text())
    assert len(doc["spans"]) > before
    ap = named(doc, "approval issue_credit_memo")[0]
    kids = [s for s in doc["spans"] if s["parent_id"] == ap["span_id"]]
    assert kids[0]["name"] == "execute_tool issue_credit_memo" and kids[0]["outputs"]["committed"]
    assert [s for s in doc["spans"] if s["parent_id"] == kids[0]["span_id"] and s["name"] == "guard propose_credit"]


class _Reply:
    stop_reason = "end_turn"

    class usage:
        input_tokens, output_tokens = 1000, 500

    content = [type("B", (), {"type": "text", "text": '{"intent": "status_check"}'})()]


def _fake_anthropic(monkeypatch, reply, seen):
    import anthropic

    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                seen.append(kw)
                return reply

    monkeypatch.setattr(anthropic, "Anthropic", lambda: Client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")


def test_model_call_span_has_tokens_and_cost_and_no_prompt(tmp_path, monkeypatch):
    seen = []
    _fake_anthropic(monkeypatch, _Reply(), seen)
    monkeypatch.delenv("CLASSIFIER_MODEL", raising=False)
    tr = trace.Trace("T", tmp_path)
    with tr.span("classify"):
        llm.complete("classify", "system", "secret ticket text")
    chat = tr.find("chat")[0]
    assert chat["name"] == "chat claude-haiku-5-5"
    assert chat["outputs"]["cost_usd"] == pytest.approx((1000 * 0.10 + 500 * 0.50) / 1e6)
    assert "secret ticket text" not in json.dumps(tr.to_dict())
    assert seen[0]["output_config"] == {"effort": "low"}


def test_model_names_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("CLASSIFIER_MODEL", "my-model")
    monkeypatch.setenv("DRAFT_MODEL", "")
    assert llm.model_name("classify") == "my-model" and llm.model_name("draft") == "claude-sonnet-5-5"
    assert llm.cost_usd("my-model", 10, 10) is None            # unknown price is never shown as zero


@pytest.mark.parametrize("stop,code", [("refusal", "MODEL_REFUSED"), ("max_tokens", "MODEL_TRUNCATED")])
def test_refused_or_cut_off_replies_are_errors(monkeypatch, stop, code):
    reply = _Reply()
    reply.stop_reason = stop
    _fake_anthropic(monkeypatch, reply, [])
    with pytest.raises(llm.LLMError) as e:
        llm.complete("draft", "s", "u")
    assert e.value.code == code


def test_masking_needs_no_database(tmp_path, monkeypatch):
    """A fresh clone has no northstar.db: the names to mask come from the exports."""
    monkeypatch.setattr(trace.data, "DB_PATH", tmp_path / "absent.db")
    trace._sensitive.cache_clear()
    pairs = dict(trace._sensitive())
    assert len(pairs) > 30 and any(v.startswith("STF-") for v in pairs.values())
    assert trace.mask(next(k for k, v in pairs.items() if v.startswith("STF-"))).startswith("STF-")
