import json

import pytest

from northstar_pilot import classify, data, intake
from northstar_pilot.agent import gather_evidence
from northstar_pilot.erp_mock import ErpMock
from northstar_pilot.trace import Trace

TICKETS = {t.ticket_id: t for t in intake.load_tickets()}


@pytest.fixture(scope="module")
def erp():
    return ErpMock()


def run(erp, n, tmp_path):
    t = TICKETS[f"TKT-2026-{n}"]
    c = classify.classify(t, ask=lambda s, u: (_ for _ in ()).throw(AssertionError("no model")))
    tr = Trace(t.ticket_id, tmp_path)
    return gather_evidence(t, c, erp, tr), tr


def test_excursion_ticket_has_full_chain(erp, tmp_path):
    ev, tr = run(erp, 1009, tmp_path)
    assert ev["shipment"]["shipment_id"] == "SHP-9009"
    assert ev["account"]["account_id"] == ev["shipment"]["account_id"]
    assert ev["product"]["product_id"] == ev["shipment"]["product_id"]
    assert ev["lot"]["lot_id"] == ev["shipment"]["lot_id"]
    assert ev["sensor_log"]["sensor_log_id"] == ev["shipment"]["sensor_log_id"]
    assert ev["excursion"]["verdict"] == "TERMINAL" and ev["excursion"]["freeze"] is True
    assert 1 <= len(ev["policies"]) <= 3 and all(p["citation"] for p in ev["policies"])
    assert ev["ok"] and ev["region"] in ("US", "EU", "IN")
    top = [s["name"] for s in tr.spans if s["parent_id"] == 0]
    assert top == ["lookups", "excursion", "glossary", "retrieve"]
    assert tr.find("execute_tool lookup_shipment")


def test_parent_account_is_fetched(erp, tmp_path):
    ev, _ = run(erp, 1003, tmp_path)
    acc = ev["account"]
    assert (acc["parent_account_id"] is None) == (ev["parent_account"] is None)


def test_glossary_runs_with_the_excursion_verdict(erp, tmp_path):
    ev, _ = run(erp, 1006, tmp_path)
    assert ev["glossary"]["terms"], "the hold word must be resolved"


def test_stock_check_finds_lots_without_a_shipment(erp, tmp_path):
    ev, _ = run(erp, 1030, tmp_path)
    assert ev["shipment"] is None and ev["hub"] == "EU-FRA"
    assert ev["lots"] and all(l["product_id"] == "PRD-101" and l["hub"] == "EU-FRA" for l in ev["lots"])
    assert ev["ok"]


def test_policy_question_needs_no_shipment(erp, tmp_path):
    ev, _ = run(erp, 1028, tmp_path)
    assert ev["ok"] and ev["policies"]


def test_out_of_scope_does_no_lookups_or_retrieval(erp, tmp_path):
    ev, _ = run(erp, 1031, tmp_path)
    assert ev["ok"] and ev["shipment"] is None and ev["policies"] == []


def test_unknown_shipment_is_a_recorded_error_not_a_crash(erp, tmp_path):
    t = intake.Ticket(ticket_id="X-1", sender="a@b.c", subject="status SHP-9999", body="status of SHP-9999")
    c = classify.classify(t)
    ev = gather_evidence(t, c, erp, Trace("X-1", tmp_path))
    assert ev["ok"] is False and ev["errors"][0]["code"] == "NOT_FOUND" and ev["errors"][0]["retryable"] is False


def test_database_missing_is_a_visible_error(tmp_path):
    bad = ErpMock(tmp_path / "nope.db")
    t = TICKETS["TKT-2026-1021"]
    c = classify.classify(t)
    ev = gather_evidence(t, c, bad, Trace(t.ticket_id, tmp_path))
    assert ev["ok"] is False and ev["errors"]


def test_every_ticket_gathers_without_raising(erp, tmp_path):
    for tid in TICKETS:
        t = TICKETS[tid]
        c = classify.classify(t)
        ev = gather_evidence(t, c, erp, Trace(tid, tmp_path))
        assert "errors" in ev
        if c.intent != "out_of_scope" and c.shipment_id:
            assert ev["shipment"] is not None, tid


def test_trace_file_is_written_json(tmp_path):
    tr = Trace("TKT-T", tmp_path)
    with tr.span("a", x=1) as s:
        s["out"] = {"k": "v"}
    with pytest.raises(ValueError):
        with tr.span("b"):
            raise ValueError("boom")
    path = tr.save()
    d = json.loads(path.read_text())
    a, b = d["spans"][1], d["spans"][2]
    assert a["outputs"] == {"out": {"k": "v"}} and a["status"] == "ok" and a["start"] and a["end"]
    assert b["status"] == "error" and b["outputs"]["error"]["type"] == "ValueError" and d["spans"][0]["status"] == "error"
