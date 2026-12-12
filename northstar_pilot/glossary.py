"""Glossary: map each confused word in a ticket to exactly one concept, before any rule fires.

The table is Phase 5, Step 5.4 of the guide (documented model: guardrails/glossary.ttl).
This module holds no policy. It only looks at stored facts ("evidence") and says which
meaning of the word the data supports. Two meanings left, or none, returns
NEEDS_CLARIFICATION: ask the customer or agent, never guess. A ticket's own words never
decide the concept; the record does (MEMO-2026-10).

Evidence keys (all come from lookups, never from ticket text):
    shipment_status, account_status, lot_status, subrogation_open, is_controlled,
    excursion_verdict (WITHIN_BUDGET, QP_REQUIRED, TERMINAL, QA_QUARANTINE / UNVERIFIED)
A key that is missing means "not looked up": the data cannot decide.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import data

RESOLVED = "RESOLVED"
NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"

# Concept id (this module) -> concept name in guardrails/glossary.ttl.
TTL_NAME = {
    "CREDIT_HOLD": "CreditHold", "QA_QUARANTINE": "QAQuarantineHold",
    "CARRIER_HOLD": "CarrierCustomsHold", "COMPLIANCE_BLOCK": "ComplianceBlock",
    "CREDIT_MEMO": "CreditMemo", "CARRIER_SUBROGATION": "CarrierSubrogation",
    "RECALL_REMEDIATION": "RecallRemediationCredit",
    "WITHIN_BUDGET": "WithinBudgetExcursion", "REGIONAL_QP_EXCURSION": "RegionalQPExcursion",
    "TERMINAL_BREACH": "TerminalBreach", "TELEMETRY_GAP": "TelemetryGap",
    "ADDRESS_CORRECTION": "AddressCorrection", "CONTROLLED_REROUTE": "ControlledReroute",
}

# word family -> (regex for the words, label shown to the agent)
_WORDS = {
    "hold": re.compile(r"\b(?:hold|holds|held)\b", re.I),
    "write-off": re.compile(r"\b(?:write[- ]?offs?|credits?|make us whole)\b", re.I),
    "excursion": re.compile(r"\b(?:excursions?|warm box(?:es)?)\b", re.I),
    "redirect": re.compile(r"\b(?:redirect(?:ed|ing)?|re-?rout(?:e|ed|ing))\b", re.I),
}


def _term(word: str, concept: Optional[str], decided_by: Optional[str], candidates: list[str], why: str = "") -> dict:
    return {
        "word": word, "concept": concept, "decided_by": decided_by, "candidates": candidates,
        "status": RESOLVED if concept else NEEDS_CLARIFICATION,
        "reason": why,
    }


def _hold(ev: dict) -> tuple[Optional[str], Optional[str], str]:
    """hold: credit hold (Finance) | QA quarantine (QA) | carrier/customs (carrier desk) | compliance block."""
    hits: list[tuple[str, str]] = []
    if ev.get("account_status") == "CREDIT_HOLD":
        hits.append(("CREDIT_HOLD", "account_status=CREDIT_HOLD"))
    if ev.get("shipment_status") == "HELD_FINANCE":
        hits.append(("CREDIT_HOLD", "shipment_status=HELD_FINANCE"))
    if ev.get("lot_status") == "QUARANTINE":
        hits.append(("QA_QUARANTINE", "lot_status=QUARANTINE"))
    if ev.get("shipment_status") == "HELD_QA":
        hits.append(("QA_QUARANTINE", "shipment_status=HELD_QA"))
    if ev.get("shipment_status") in ("DELAYED_IN_TRANSIT",):
        hits.append(("CARRIER_HOLD", f"shipment_status={ev['shipment_status']}"))
    if ev.get("shipment_status") == "BLOCKED_COMPLIANCE" or ev.get("account_status") == "SUSPENDED":
        hits.append(("COMPLIANCE_BLOCK", "shipment_status=BLOCKED_COMPLIANCE or account_status=SUSPENDED"))
    concepts = sorted({c for c, _ in hits})
    if len(concepts) == 1:
        return concepts[0], " + ".join(f for _, f in hits), ""
    if not concepts:
        return None, None, "no stored status says which kind of hold this is"
    return None, None, "stored statuses point at more than one kind of hold: " + ", ".join(concepts)


def _write_off(ev: dict) -> tuple[Optional[str], Optional[str], str]:
    """write-off / credit: carrier subrogation, then recall remediation, else credit memo."""
    if "subrogation_open" not in ev or "lot_status" not in ev:
        return None, None, "subrogation_open and lot_status were not looked up"
    if ev["subrogation_open"]:
        return "CARRIER_SUBROGATION", "subrogation_open=true", ""
    if ev["lot_status"] == "RECALL":
        return "RECALL_REMEDIATION", "lot_status=RECALL", ""
    return "CREDIT_MEMO", "subrogation_open=false and lot_status!=RECALL", ""


_EXCURSION = {
    "WITHIN_BUDGET": "WITHIN_BUDGET", "WITHIN_BUDGET_PENDING_QA": "WITHIN_BUDGET",
    "QP_REQUIRED": "REGIONAL_QP_EXCURSION", "TERMINAL": "TERMINAL_BREACH",
    "QA_QUARANTINE": "TELEMETRY_GAP", "UNVERIFIED": "TELEMETRY_GAP",
}


def _excursion(ev: dict) -> tuple[Optional[str], Optional[str], str]:
    """excursion / warm box: decided by the excursion calculator's verdict (excursion.py)."""
    v = ev.get("excursion_verdict")
    if v is None:
        return None, None, "the excursion calculator has not been run for this shipment"
    if v not in _EXCURSION:
        return None, None, f"unknown excursion verdict {v!r}"
    return _EXCURSION[v], f"excursion_verdict={v}", ""


def _redirect(ev: dict) -> tuple[Optional[str], Optional[str], str]:
    """redirect / reroute: controlled reroute vs address correction, by the product's is_controlled."""
    if not isinstance(ev.get("is_controlled"), bool):
        return None, None, "is_controlled was not looked up"
    if ev["is_controlled"]:
        return "CONTROLLED_REROUTE", "is_controlled=true", ""
    return "ADDRESS_CORRECTION", "is_controlled=false", ""


_RESOLVERS = {"hold": _hold, "write-off": _write_off, "excursion": _excursion, "redirect": _redirect}
_CANDIDATES = {
    "hold": ["CREDIT_HOLD", "QA_QUARANTINE", "CARRIER_HOLD", "COMPLIANCE_BLOCK"],
    "write-off": ["CREDIT_MEMO", "CARRIER_SUBROGATION", "RECALL_REMEDIATION"],
    "excursion": ["WITHIN_BUDGET", "REGIONAL_QP_EXCURSION", "TERMINAL_BREACH", "TELEMETRY_GAP"],
    "redirect": ["ADDRESS_CORRECTION", "CONTROLLED_REROUTE"],
}


def resolve_terms(ticket_text: str, evidence: dict[str, Any]) -> dict:
    """Return one resolved concept (and the field that decided it) per ambiguous word found.

    {"terms": [{word, concept, decided_by, status, candidates, reason}], "needs_clarification": bool}
    Each word family appears once. The text only says WHICH words to resolve; the evidence
    decides what they mean.
    """
    text = ticket_text if isinstance(ticket_text, str) else ""
    ev = evidence if isinstance(evidence, dict) else {}
    terms = []
    for word, rx in _WORDS.items():
        if rx.search(text):
            concept, decided_by, why = _RESOLVERS[word](ev)
            terms.append(_term(word, concept, decided_by, _CANDIDATES[word], why))
    return {"terms": terms, "needs_clarification": any(t["status"] != RESOLVED for t in terms)}


def evidence_for_shipment(shipment_id: str, con=None) -> dict[str, Any]:
    """Build the evidence dict from the data layer for one shipment (a lookup, not ticket text)."""
    own = con is None
    con = con or data.connect()
    try:
        s = data.get(data.Shipment, shipment_id, con)
        if s is None:
            return {}
        acc = data.get(data.Account, s.account_id, con)
        lot = data.get(data.Lot, s.lot_id, con)
        prod = data.get(data.Product, s.product_id, con)
        return {
            "shipment_status": s.shipment_status,
            "account_status": acc.account_status if acc else None,
            "lot_status": lot.lot_status if lot else None,
            "subrogation_open": s.subrogation_open,
            "is_controlled": prod.is_controlled if prod else None,
        }
    finally:
        if own:
            con.close()
