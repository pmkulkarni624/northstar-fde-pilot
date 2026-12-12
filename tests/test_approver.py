"""Tests for find_approver (Step 5.7) and requires_approval_by: escalation is a query, not a prompt."""
import pytest

from northstar_pilot import data, guard
from northstar_pilot.guard import NoApproverError, find_approver


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    data.load_all(path)
    c = data.connect(path)
    yield c
    c.close()


def ids(people):
    return [p["staff_id"] for p in people]


def test_india_ops_lead_is_stf_118_never_stf_106(con):
    got = ids(find_approver("Ops_Team_Lead", "IN", 8000, con=con))
    assert got == ["STF-118"] and "STF-106" not in got


def test_ops_lead_alias(con):
    assert ids(find_approver("Ops Lead", "IN", 8000, con=con)) == ["STF-118"]


def test_20000_us_credit_needs_controller_and_vp(con):
    assert ids(find_approver("credit", "US", 20000, con=con)) == ["STF-111", "STF-113"]
    assert ids(find_approver("Finance_Controller", "US", 20000, con=con)) == ["STF-111", "STF-113"]


def test_eu_quarantine_release_goes_to_stf_110(con):
    assert ids(find_approver("QA_Qualified_Person", "EU", 0, con=con)) == ["STF-110"]


@pytest.mark.parametrize("region,qp", [("US", "STF-109"), ("IN", "STF-108"), ("EU", "STF-110")])
def test_qp_by_jurisdiction(con, region, qp):
    assert ids(find_approver("QP", region, con=con)) == [qp]


def test_eu_credit_over_15000_uses_us_controller_until_q32(con):
    assert ids(find_approver("credit", "EU", 20000, con=con)) == ["STF-111", "STF-113"]


@pytest.mark.parametrize("amount,region,expect", [
    (2500, "US", ["STF-102"]), (2500, "IN", ["STF-101", "STF-104"]), (2501, "US", ["STF-105"]),
    (15000, "EU", ["STF-107"]), (15001, "IN", ["STF-112", "STF-113"]),
])
def test_credit_routing_by_amount(con, amount, region, expect):
    assert ids(find_approver("credit", region, amount, con=con)) == expect


def test_amount_above_every_limit_has_no_approver(con):
    with pytest.raises(NoApproverError) as e:
        find_approver("credit", "US", 200000, con=con)
    assert e.value.escalate_to == {"queue": "OPS_LEAD", "staff_id": "STF-113"}
    err = e.value.as_error()
    assert err["ok"] is False and err["code"] == "NO_APPROVER" and err["retryable"] is False


def test_nobody_active_in_the_region_escalates_to_a_named_person(con):
    staff = [s.model_copy(update={"availability_status": "ON_LEAVE"}) if s.role == "Ops_Team_Lead" and s.primary_hub.startswith("IN") else s
             for s in data.all_rows(data.Staff, con)]
    with pytest.raises(NoApproverError) as e:
        find_approver("Ops_Team_Lead", "IN", 5000, staff=staff)
    assert e.value.escalate_to["staff_id"] == "STF-113"          # never "any manager"


def test_fallback_must_itself_be_active(con):
    staff = [s.model_copy(update={"availability_status": "ON_LEAVE"}) if s.staff_id in ("STF-118", "STF-113") else s
             for s in data.all_rows(data.Staff, con)]
    with pytest.raises(NoApproverError) as e:
        find_approver("Ops_Team_Lead", "IN", 5000, staff=staff)
    assert e.value.escalate_to == {"queue": "COMPLIANCE", "staff_id": "STF-114"}


def test_on_leave_staff_are_never_returned(con):
    every: set = set()
    for r in ("US", "EU", "IN"):
        for role in ("Tier1_Support_Agent", "Ops_Team_Lead", "QA_Qualified_Person"):
            try:
                every |= {p["staff_id"] for p in find_approver(role, r, 0, con=con)}
            except NoApproverError:
                pass
    assert "STF-106" not in every and every


@pytest.mark.parametrize("args", [("nobody", "US", 1), ("QP", "MARS", 1), ("QP", "US", -5), ("QP", "US", "lots"), ("QP", "US", True), (None, "US", 1)])
def test_bad_input_is_rejected(con, args):
    with pytest.raises(ValueError):
        find_approver(*args, con=con)


def test_guard_result_names_who_must_approve(con):
    d = guard.check("propose_credit", {"shipment_id": "SHP-9056", "amount_usd": 18000}, con=con)
    assert d["requires_approval_by"] == [{"role": "Finance_Controller", "staff_ids": ["STF-111"]},
                                         {"role": "VP_Operations", "staff_ids": ["STF-113"]}]
    d = guard.check("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 3000}, con=con)
    assert d["requires_approval_by"] == [{"role": "Ops_Team_Lead", "staff_ids": ["STF-105"]}]
    assert guard.check("propose_credit", {"shipment_id": "SHP-9014", "amount_usd": 1650}, con=con)["requires_approval_by"] == []
    d = guard.check("propose_replacement", {"original_shipment_id": "SHP-9020", "quantity": 15, "lot_id": "LOT-NB-2202"}, con=con)
    assert d["requires_approval_by"] == [{"role": "Ops_Team_Lead", "staff_ids": ["STF-107"]}]
