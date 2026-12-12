"""pytest wrapper around guardrails/tests.yaml: one test per rule case and per dictionary case,
plus rule coverage and the guard-eval gate (zero missed blocks)."""
import sys
from pathlib import Path

import pytest
import yaml

GR = Path(__file__).resolve().parent.parent / "guardrails"
sys.path.insert(0, str(GR))
pytest.importorskip("rdflib")
pytest.importorskip("pyshacl")
import eval_guard  # noqa: E402
import guard  # noqa: E402
import run_tests  # noqa: E402

SPEC = yaml.safe_load((GR / "tests.yaml").read_text())


@pytest.mark.parametrize("t", SPEC["rule_tests"], ids=lambda t: t["id"])
def test_rule_case(t):
    ok, d, why = run_tests.run_rule_test(t)
    assert ok, f"{why}: {d['messages']}"


@pytest.mark.parametrize("t", SPEC["glossary_tests"], ids=lambda t: t["id"])
def test_dictionary_case(t):
    ok, why = run_tests.run_glossary_test(t)
    assert ok, why


def test_every_rule_has_block_and_allow():
    cover = {r: set() for r in run_tests.ALL_RULES}
    for t in SPEC["rule_tests"]:
        cover[t["rule"]].add(t["expect"])
    assert all(v == {"block", "allow"} for v in cover.values()), {r: v for r, v in cover.items() if v != {"block", "allow"}}


def test_glossary_concepts_complete():
    assert run_tests.glossary_label_check() == []


def test_guard_eval_gate():
    assert eval_guard.main() == 0


def test_unknown_tool_and_guard_fault_fail_closed(monkeypatch):
    assert guard.validate_action("send_email", {}, {})["allowed"] is False
    monkeypatch.setattr(guard, "build_action", lambda *a, **k: 1 / 0)
    d = guard.validate_action("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 1}, {})
    assert d["allowed"] is False and d["rule_ids"] == ["GUARD_UNAVAILABLE"]


def test_mutations_do_not_leak_between_tests():
    before = guard.validate_action("propose_reroute", {"shipment_id": "SHP-9025", "new_address": "2010 S Cedar St"})
    with guard.with_overrides([{"s": "ACC-016", "p": "licenceStatus", "o": "EXPIRED"}]):
        pass
    after = guard.validate_action("propose_reroute", {"shipment_id": "SHP-9025", "new_address": "2010 S Cedar St"})
    assert before["rule_ids"] == after["rule_ids"] == ["GR-06"]
