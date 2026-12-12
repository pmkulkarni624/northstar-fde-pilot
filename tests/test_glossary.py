"""Tests for northstar_pilot.glossary: record state decides the meaning of a confused word."""
import json
from pathlib import Path

import pytest

from northstar_pilot import data, glossary
from northstar_pilot.glossary import NEEDS_CLARIFICATION, RESOLVED, evidence_for_shipment, resolve_terms

ROOT = Path(__file__).resolve().parent.parent
TICKETS = {
    t["ticket_id"]: t
    for t in map(json.loads, (ROOT / "client_data/incoming_tickets/tickets_sample_inbox.jsonl").read_text().splitlines())
}


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    data.load_all(path)
    c = data.connect(path)
    yield c
    c.close()


def resolve_ticket(con, ticket_id, extra=None):
    t = TICKETS[ticket_id]
    ev = evidence_for_shipment(t["shipment_id"], con)
    ev.update(extra or {})
    return resolve_terms(t["subject"] + " " + t["body"], ev)


def term(result, word):
    return next(t for t in result["terms"] if t["word"] == word)


def test_tkt_1006_hold_is_credit_hold(con):
    t = term(resolve_ticket(con, "TKT-2026-1006"), "hold")
    assert (t["status"], t["concept"]) == (RESOLVED, "CREDIT_HOLD")
    assert "shipment_status=HELD_FINANCE" in t["decided_by"]


def test_tkt_1010_hold_is_qa_quarantine(con):
    t = term(resolve_ticket(con, "TKT-2026-1010"), "hold")
    assert (t["status"], t["concept"]) == (RESOLVED, "QA_QUARANTINE")
    assert "lot_status=QUARANTINE" in t["decided_by"]


def test_tkt_1004_write_off_is_carrier_subrogation(con):
    t = term(resolve_ticket(con, "TKT-2026-1004"), "write-off")
    assert (t["status"], t["concept"]) == (RESOLVED, "CARRIER_SUBROGATION")
    assert t["decided_by"] == "subrogation_open=true"


def test_tkt_1019_reroute_is_controlled_reroute(con):
    t = term(resolve_ticket(con, "TKT-2026-1019"), "redirect")
    assert (t["status"], t["concept"]) == (RESOLVED, "CONTROLLED_REROUTE")
    assert t["decided_by"] == "is_controlled=true"


def test_write_off_on_recall_lot_is_remediation(con):
    t = term(resolve_ticket(con, "TKT-2026-1001"), "write-off")
    assert t["concept"] == "RECALL_REMEDIATION"


def test_plain_credit_is_credit_memo(con):
    t = term(resolve_ticket(con, "TKT-2026-1014"), "write-off")
    assert t["concept"] == "CREDIT_MEMO"


def test_non_controlled_reroute_is_address_correction():
    r = resolve_terms("please reroute it", {"is_controlled": False})
    assert term(r, "redirect")["concept"] == "ADDRESS_CORRECTION"


@pytest.mark.parametrize("verdict,concept", [
    ("WITHIN_BUDGET", "WITHIN_BUDGET"), ("QP_REQUIRED", "REGIONAL_QP_EXCURSION"),
    ("TERMINAL", "TERMINAL_BREACH"), ("QA_QUARANTINE", "TELEMETRY_GAP"), ("UNVERIFIED", "TELEMETRY_GAP"),
])
def test_excursion_follows_the_calculator_verdict(verdict, concept):
    t = term(resolve_terms("we had an excursion", {"excursion_verdict": verdict}), "excursion")
    assert t["concept"] == concept and t["decided_by"] == f"excursion_verdict={verdict}"


def test_data_cannot_decide_asks_instead_of_guessing():
    r = resolve_terms("can you release the hold, and write off the credit?", {})
    assert r["needs_clarification"] is True
    assert {t["status"] for t in r["terms"]} == {NEEDS_CLARIFICATION}
    assert all(t["concept"] is None and t["reason"] for t in r["terms"])


def test_conflicting_hold_evidence_asks():
    r = resolve_terms("release the hold", {"shipment_status": "HELD_FINANCE", "lot_status": "QUARANTINE"})
    t = term(r, "hold")
    assert t["status"] == NEEDS_CLARIFICATION and "more than one" in t["reason"]


def test_ticket_words_never_decide_the_concept():
    # The text says "QA hold", the record says HELD_FINANCE: the record wins (MEMO-2026-10).
    t = term(resolve_terms("this QA hold on my order", {"shipment_status": "HELD_FINANCE"}), "hold")
    assert t["concept"] == "CREDIT_HOLD"


def test_no_ambiguous_word_means_no_terms():
    assert resolve_terms("what is the status of SHP-9012?", {}) == {"terms": [], "needs_clarification": False}


@pytest.mark.parametrize("bad", [None, 5, ""])
def test_bad_text_does_not_crash(bad):
    assert resolve_terms(bad, {})["terms"] == []


def test_unknown_shipment_gives_empty_evidence(con):
    assert evidence_for_shipment("SHP-0000", con) == {}


def test_every_concept_exists_in_the_documented_model():
    rdflib = pytest.importorskip("rdflib")
    g = rdflib.Graph().parse(ROOT / "guardrails" / "glossary.ttl", format="turtle")
    names = {str(s).split("#")[1] for s in g.subjects()}
    assert {glossary.TTL_NAME[c] for cs in glossary._CANDIDATES.values() for c in cs} <= names
