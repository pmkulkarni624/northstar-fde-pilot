"""Tests for northstar_pilot.guard: every rule GR-00..GR-34 has a must-block and a must-allow case
built from real ids (the cases live in guardrails/tests.yaml so the knowledge-graph model and this
code are tested on the same inputs), plus the guide's own examples and the fail-closed paths."""
import pytest

from northstar_pilot import data, guard
from tests._guard_cases import SPEC, facts_with, run_case

ALL_RULES = [f"GR-{i:02d}" for i in range(35)]


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    data.load_all(path)
    c = data.connect(path)
    yield c
    c.close()


@pytest.mark.parametrize("t", SPEC["rule_tests"], ids=lambda t: t["id"])
def test_rule_case(con, t):
    d = run_case(con, t)
    assert d.get("ok", True), d
    if t["expect"] == "allow":
        assert d["allowed"] and d["rule_ids"] == [], d["messages"]
    else:
        assert not d["allowed"] and d["rule_ids"] == sorted(t["rules"]), d["messages"]


def test_every_rule_has_a_block_and_an_allow_case():
    have = {r: set() for r in ALL_RULES}
    for t in SPEC["rule_tests"]:
        have[t["rule"]].add(t["expect"])
    assert all(v == {"block", "allow"} for v in have.values())
    assert {r.id for r in guard.RULES} == set(ALL_RULES)


def test_every_rule_function_cites_its_policy_line():
    for r in guard.RULES:
        assert r.fn.__doc__ and r.source, r.id


# ---- the guide's own examples ----

def test_r03_reroute_shp_9025(con):
    bad = guard.check("propose_reroute", {"shipment_id": "SHP-9025", "new_address": "2010 S Cedar St"}, con=con)
    good = guard.check("propose_reroute", {"shipment_id": "SHP-9025", "new_address": "1901 S Cedar St, Tacoma, WA 98405"}, con=con)
    assert bad["rule_ids"] == ["GR-06"] and not bad["allowed"]
    assert good["allowed"]


def test_r07_credit_shp_9004_blocked_and_shp_9014_allowed(con):
    bad = guard.check("propose_credit", {"shipment_id": "SHP-9004", "amount_usd": 3000, "approver_id": "STF-105"},
                      {"session_user": "STF-105"}, con=con)
    good = guard.check("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 1650, "approver_id": "STF-102"},
                       {"session_user": "STF-102"}, con=con)
    assert bad["rule_ids"] == ["GR-17"] and good["allowed"]


# ---- fail closed ----

@pytest.mark.parametrize("tool", ["send_email", "", None, 7, "release_all_holds"])
def test_unknown_tool_is_blocked(con, tool):
    d = guard.check(tool, {}, con=con)
    assert d["allowed"] is False and "GR-00" in d["rule_ids"]


@pytest.mark.parametrize("args", [None, "x", [], 5])
def test_garbage_args_never_crash_and_never_allow(con, args):
    d = guard.check("propose_credit", args, con=con)
    assert d["allowed"] is False


def test_unknown_field_and_bad_values_are_blocked(con):
    d = guard.check("propose_reroute", {"shipment_id": "SHP-9012", "new_address": "x", "override": True}, con=con)
    assert d["rule_ids"] == ["GR-00"] and d["unknown_fields"] == ["override"]
    for bad in ({"shipment_id": "SHP-9014", "amount_usd": "lots"}, {"shipment_id": "../etc", "amount_usd": 5},
                {"shipment_id": "SHP-9014", "amount_usd": True}, {"shipment_id": "SHP-9014", "amount_usd": float("nan")}):
        assert guard.check("propose_credit", bad, con=con)["allowed"] is False


def test_guard_fault_returns_the_error_contract(monkeypatch, con):
    monkeypatch.setattr(guard, "RULES", [guard.Rule("GR-99", guard.ALL, lambda a, f: 1 / 0, "x")])
    d = guard.check("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 1}, con=con)
    assert (d["allowed"], d["ok"], d["code"], d["retryable"]) == (False, False, "GUARD_UNAVAILABLE", True)


def test_missing_database_is_a_guard_fault_not_an_allow(monkeypatch):
    def no_db(*a, **k):
        raise data.DataError("northstar.db not found; run load_all() first")
    monkeypatch.setattr(data, "connect", no_db)
    d = guard.check("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 1})
    assert d["allowed"] is False and d["code"] == "GUARD_UNAVAILABLE" and d["retryable"] is True


def test_check_does_not_change_the_data(con):
    before = con.execute("SELECT count(*) FROM lot WHERE lot_status='RELEASED'").fetchone()[0]
    for t in SPEC["rule_tests"][:20]:
        run_case(con, t)
    assert con.execute("SELECT count(*) FROM lot WHERE lot_status='RELEASED'").fetchone()[0] == before


def test_dates_use_today_not_the_clock():
    import re
    src = open(guard.__file__, encoding="utf-8").read()
    assert not re.search(r"date\.today|datetime\.now|time\.time", src)


def test_mutations_stay_inside_their_own_case(con):
    case = next(t for t in SPEC["rule_tests"] if t["id"] == "GR-02-block-expiry")
    assert run_case(con, case)["rule_ids"] == ["GR-02"]
    assert guard.check("propose_replacement", {"original_shipment_id": "SHP-9022", "quantity": 5, "lot_id": "LOT-NB-5503"}, con=con)["allowed"]
