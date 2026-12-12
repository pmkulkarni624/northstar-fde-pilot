"""Tests for northstar_pilot.excursion on real shipments, boundaries and bad input."""
import sys
from pathlib import Path

import pytest

from northstar_pilot import data, excursion
from northstar_pilot.excursion import QA_QUARANTINE, QP_REQUIRED, TERMINAL, WITHIN, evaluate, evaluate_shipment

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    data.load_all(path)
    c = data.connect(path)
    yield c
    c.close()


@pytest.mark.parametrize("shp,verdict,guide", [
    ("SHP-9002", TERMINAL, "TERMINAL"),        # 2.8 + 1.8 = 4.6 h > 4 h
    ("SHP-9009", TERMINAL, "TERMINAL"),        # freeze -1.2 C
    ("SHP-9021", TERMINAL, "TERMINAL"),        # 9.5 h > 8 h
    ("SHP-9015", QP_REQUIRED, "QP_REQUIRED"),  # EU biologic 5.5 h > 4 h
    ("SHP-9008", QP_REQUIRED, "QP_REQUIRED"),  # gene therapy anomaly
    ("SHP-9016", QA_QUARANTINE, "UNVERIFIED"), # telemetry gap
    ("SHP-9005", WITHIN, "WITHIN_BUDGET"),
    ("SHP-9019", WITHIN, "WITHIN_BUDGET"),
])
def test_real_shipments(con, shp, verdict, guide):
    r = evaluate_shipment(shp, con)
    assert r["ok"] and r["verdict"] == verdict and r["guide_verdict"] == guide
    assert r["reasons"] and r["rule_refs"]


def test_numbers_are_returned(con):
    r = evaluate_shipment("SHP-9002", con)
    assert (r["total_hours"], r["limit_hours"], r["peak_c"], r["ceiling_c"], r["freeze"]) == (4.6, 4.0, -54.2, -50.0, False)
    assert evaluate_shipment("SHP-9009", con)["freeze"] is True


def test_gene_therapy_records_both_reasons(con):
    r = evaluate_shipment("SHP-9008", con)
    text = " | ".join(r["reasons"])
    assert "gene therapy" in text and "exceeds the 2.0 h limit" in text
    assert {"SOP-01 §2.5", "SOP-01 §2.1"} <= set(r["rule_refs"])


def test_best_verdict_is_never_safe(con):
    verdicts = {evaluate_shipment(f"SHP-90{n:02d}", con)["verdict"] for n in range(1, 61)}
    assert verdicts <= {QA_QUARANTINE, QP_REQUIRED, TERMINAL, WITHIN}


def _log(**kw):
    base = dict(sensor_status="OK", prior_lot_excursion_hours=0.0, current_leg_excursion_hours=0.0,
                min_recorded_c=3.0, max_recorded_c=6.0)
    return {**base, **kw}


PROD = dict(product_id="PRD-101", product_class="Biologic", min_temp_c=2.0, max_temp_c=8.0,
            max_cumulative_excursion_hours=12.0, regulatory_category="Rx-ColdChain")
ACC = dict(jurisdiction="US")


def test_total_equal_to_limit_is_within_budget():
    assert evaluate(_log(prior_lot_excursion_hours=6.0, current_leg_excursion_hours=6.0), PROD, ACC)["verdict"] == WITHIN


def test_peak_exactly_at_ceiling_is_within_and_above_is_terminal():
    assert evaluate(_log(max_recorded_c=15.0), PROD, ACC)["verdict"] == WITHIN
    assert evaluate(_log(max_recorded_c=15.1), PROD, ACC)["verdict"] == TERMINAL


def test_eu_boundary_is_four_hours():
    eu = dict(jurisdiction="EU")
    assert evaluate(_log(current_leg_excursion_hours=4.0), PROD, eu)["verdict"] == WITHIN
    assert evaluate(_log(current_leg_excursion_hours=4.1), PROD, eu)["verdict"] == QP_REQUIRED
    assert evaluate(_log(current_leg_excursion_hours=4.1), PROD, ACC)["verdict"] == WITHIN


def test_over_budget_in_eu_is_terminal_not_just_qp():
    assert evaluate(_log(current_leg_excursion_hours=13.0), PROD, dict(jurisdiction="EU"))["verdict"] == TERMINAL


def test_label_alone_is_not_trusted():
    # The label says TERMINAL_EXCURSION but the numbers are fine: recomputed, so within budget.
    assert evaluate(_log(sensor_status="TERMINAL_EXCURSION"), PROD, ACC)["verdict"] == WITHIN
    # The label says OK but the log shows a freeze: terminal.
    assert evaluate(_log(sensor_status="OK", min_recorded_c=-0.1), PROD, ACC)["verdict"] == TERMINAL


def test_unknown_ceiling_goes_to_a_qp():
    ctrl = dict(product_id="PRD-302", product_class="Controlled_Substance", min_temp_c=2.0, max_temp_c=8.0,
                max_cumulative_excursion_hours=8.0, regulatory_category="Schedule-II")
    r = evaluate(_log(), ctrl, ACC)
    assert r["verdict"] == QP_REQUIRED and r["ceiling_c"] is None


@pytest.mark.parametrize("bad", [
    dict(prior_lot_excursion_hours=None), dict(current_leg_excursion_hours=float("nan")),
    dict(prior_lot_excursion_hours=-1.0), dict(min_recorded_c=9.0, max_recorded_c=3.0),
])
def test_corrupt_log_is_unverified(bad):
    assert evaluate(_log(**bad), PROD, ACC)["verdict"] == QA_QUARANTINE


@pytest.mark.parametrize("args", [({}, PROD, ACC), (_log(), {}, ACC), (_log(), PROD, {}), (None, None, None)])
def test_unusable_input_returns_the_error_contract(args):
    r = evaluate(*args)
    assert r["ok"] is False and r["code"] == "INVALID_INPUT" and r["retryable"] is False and r["message"]


def test_unknown_shipment_returns_not_found(con):
    r = evaluate_shipment("SHP-0000", con)
    assert (r["ok"], r["code"]) == (False, "NOT_FOUND")


def test_database_problems_return_a_retryable_error(tmp_path, monkeypatch):
    import sqlite3
    empty = sqlite3.connect(tmp_path / "empty.db")  # no tables
    r = evaluate_shipment("SHP-9002", empty)
    assert (r["ok"], r["code"], r["retryable"]) == (False, "DATA_UNAVAILABLE", True)

    def boom(*a, **k):
        raise data.DataError("northstar.db not found; run load_all() first")
    monkeypatch.setattr(data, "connect", boom)
    r = evaluate_shipment("SHP-9002")
    assert (r["ok"], r["code"], r["retryable"]) == (False, "DATA_UNAVAILABLE", True)


# ---- cross-checks against the guard (Step 5.3), so the two never drift apart ----

def _guard():
    sys.path.insert(0, str(ROOT / "guardrails"))
    pytest.importorskip("pyshacl")
    import guard
    return guard


def test_ceilings_match_the_guard_map(con):
    guard = _guard()
    from rdflib import Literal
    g = guard.load()["base"]
    for p in data.all_rows(data.Product, con):
        mapped = g.value(guard.NS[p.product_id], guard.NS.ceilingC)
        want = excursion.peak_ceiling_c(p.product_id, p.product_class, p.regulatory_category)
        assert (None if mapped is None else float(mapped)) == want, p.product_id


def test_verdicts_agree_with_the_guard_on_every_shipment(con):
    """A favourable reply is allowed by the guard exactly when the calculator says WITHIN."""
    guard = _guard()
    for s in data.all_rows(data.Shipment, con):
        v = evaluate_shipment(s.shipment_id, con)["verdict"]
        d = guard.validate_action("draft_reply", {"shipment_id": s.shipment_id,
                                                  "disposition_statement": "within_budget_pending_qa"}, {})
        assert d["allowed"] == (v == WITHIN), (s.shipment_id, v, d["rule_ids"])
