"""Write the customer reply. The decision is already made; this only words it.

The reply is built from a fixed template filled with looked-up facts. When a model key
exists, the model may reword the same facts (it never sees the ticket text, only the
decision and evidence). Either way, code checks the text before it is returned:

  * under 150 words, and it cites a policy section (doc, version, section)
  * never says "safe / cleared / OK to use" (any wording) next to a QA/terminal verdict
  * a model draft carries no notes about its own input or instructions, and claims no proposal
    or temperature budget that the decision does not support
  * claims an action only if one was done (guard GR-31) and cites only CURRENT documents (GR-27)
  * the whole draft goes through guard.check("draft_reply") (GR-09 .. GR-15, GR-27, GR-31)

A model draft that fails gets one redraft with the violations listed; then the template is used.
"""

from __future__ import annotations

import json
import re
from typing import Callable, Optional

from . import guard, llm
from .intake import Ticket

MAX_WORDS = 150
_UNSAFE_VERDICTS = ("TERMINAL", "QP_REQUIRED", "QA_QUARANTINE")
_SAFE_CLAIM = re.compile(
    r"\b(safe to (use|administer|consume|dispense)|(is|are) safe|cleared (to|for)|ok(ay)? to use|fine to use|"
    r"good to use|can be used|may be used|ready (for|to) use|usable)\b", re.I)
_ACTION_CLAIM = re.compile(
    r"\b(has|have|had|been|is now|we've|we have|i've)\s+(approved|issued|posted|released|dispatched|refunded|credited|"
    r"rerouted|reshipped|sent|escalated|cleared)\b", re.I)
_INTERNAL_CODE = re.compile(r"\b[A-Z]{2,}(?:_[A-Z0-9]+)+\b")
_INTERNAL_PHRASE = re.compile(r"block(?:ed)? and escalate|(?:the|this) decision is final", re.I)
# A model talking about its own input instead of to the customer.
_META = re.compile(
    r"\bJSON\b|\bbaseline\b|\breword(?:ed|ing)?\b|\bfacts\b|\bviolation notes?\b|<[a-z_]+>|"
    r"\bhere(?: is|'s) (?:the|a|my) (?:\w+ ){0,2}(?:reply|draft|version|response)\b|(?-i:\b[a-z]+(?:_[a-z]+)+\b)", re.I)
_VERSION = re.compile(r"^[0-9][0-9.]*$")


def _words(text: str) -> int:
    return len(text.split())


def _cite_ids(ev: dict) -> list[str]:
    out = []
    for p in ev.get("policies", [])[:2]:
        out.append(f"{p['doc_id']}@{p['version']}" if _VERSION.match(str(p["version"])) else p["doc_id"])
    return list(dict.fromkeys(out))


def _names(targets: list[dict]) -> str:
    return ", ".join(f"{t['full_name'] or t['staff_id']} ({t['staff_id']}, {t['role'].replace('_', ' ')})" for t in targets)


def _band(ev: dict) -> str:
    p = ev.get("product") or {}
    return f"{p['min_temp_c']:g} to {p['max_temp_c']:g} °C" if p.get("min_temp_c") is not None else "its labelled"


def _sentence(text: str, limit: int = 220) -> str:
    text = " ".join(re.sub(r"[#|*`>-]+", " ", text).split())
    cut = text[:limit]
    if len(text) > limit:
        cut = cut.rsplit(" ", 1)[0] + " …"
    return cut


# Claims a model draft may only make when the matching fact was given to it.
_PROPOSAL_CLAIM = re.compile(
    r"\b(?:is|are|has been|have been) (?:proposed|prepared)\b|\bprepared a proposed\b|\bpending (?:our |your |staff )?approval\b", re.I)
_BUDGET_CLAIM = re.compile(r"\bwithin (?:(?:the|its) )?(?:\w+ ){0,2}budget\b", re.I)


def _temps_relevant(d: dict) -> bool:
    """Temperature figures belong in excursion and status answers, and wherever the verdict blocks use."""
    return d["intent"] in ("excursion_clearance", "status_check") or d["verdict"] in _UNSAFE_VERDICTS


def _facts(ticket: Ticket, d: dict, ev: dict, act_result: Optional[dict]) -> dict:
    """Everything a reply may say. Ticket text is not in here."""
    ship, lot, prod = ev.get("shipment") or {}, ev.get("lot") or {}, ev.get("product") or {}
    ex = ev.get("excursion") or {}
    log = ev.get("sensor_log") or {}
    temps = _temps_relevant(d)
    ex, log = (ex, log) if temps else ({}, {})
    band = temps or d["intent"] in ("policy_question", "stock_check")
    preview = d["outcome"] == "PREVIEW_WRITE"       # a blocked action is not a proposal
    call = (d.get("call") or {}) if preview else {}
    return {
        "outcome": d["outcome"], "intent": d["intent"], "situations": d["situations"],
        "verdict": d["verdict"] if temps else None,
        "shipment_id": ship.get("shipment_id"), "shipment_status": ship.get("shipment_status"),
        "origin_hub": ship.get("origin_hub"), "product": prod.get("product_name"), "product_id": prod.get("product_id"),
        "lot_id": lot.get("lot_id"), "lot_status": lot.get("lot_status"), "lot_expiry": lot.get("expiry_date"),
        "band": _band(ev) if band else None,
        "recorded_min_c": log.get("min_recorded_c"), "recorded_max_c": log.get("max_recorded_c"),
        "excursion_total_h": ex.get("total_hours") if ex.get("ok") else None,
        "excursion_limit_h": ex.get("limit_hours") if ex.get("ok") else None,
        "excursion_peak_c": ex.get("peak_c") if ex.get("ok") else None,
        "freeze": bool(ex.get("ok") and ex.get("freeze")),
        "max_cumulative_excursion_h": prod.get("max_cumulative_excursion_hours") if band else None,
        "targets": [{"id": t["staff_id"], "name": t["full_name"], "role": t["role"]} for t in d["targets"]],
        "contacts": [{"id": t["staff_id"], "name": t["full_name"], "role": t["role"]} for t in d["contacts"]],
        "proposed_call": call.get("tool"),
        "proposed_amount_usd": (call.get("args") or {}).get("amount_usd"),
        "escalations_filed": len((act_result or {}).get("escalations", [])),
        "released_lots": [{"lot_id": l["lot_id"], "usable_qty": l["usable_qty"], "expiry": l["expiry_date"], "hub": l["hub"]}
                          for l in ev.get("lots", []) if l["lot_status"] == "RELEASED"],
        "route": d.get("route"), "citations": d["policy_refs"][:2],
    }


def render_template(ticket: Ticket, d: dict, ev: dict, act_result: Optional[dict] = None) -> str:
    f = _facts(ticket, d, ev, act_result)
    sid, sit, parts = f["shipment_id"] or "your shipment", set(d["situations"]), []
    if d["outcome"] == "OUT_OF_SCOPE":
        parts.append("Thank you for your message. This is outside what the support desk handles, so we have not acted on it.")
        if f["route"] == "account_manager":
            parts.append("Contract and pricing questions go to your account manager.")
        return " ".join(parts)

    if d["outcome"] == "ANSWER":
        intent = d["intent"]
        if intent == "status_check":
            parts.append(f"{sid} ({f['product']}) is {str(f['shipment_status']).lower().replace('_', ' ')}, origin {f['origin_hub']}. "
                         f"Lot {f['lot_id']} status on record: {f['lot_status']}, expiry {f['lot_expiry']}. "
                         f"Recorded temperature {f['recorded_min_c']} to {f['recorded_max_c']} °C against the {f['band']} band. "
                         "This is a record of readings, not a disposition.")
        elif intent == "stock_check":
            if f["released_lots"]:
                lots = "; ".join(f"{l['lot_id']} {l['usable_qty']} units, expiry {l['expiry']}" for l in f["released_lots"][:3])
                parts.append(f"Released stock of {f['product']}: {lots}. Stock is a snapshot and is not reserved.")
            else:
                parts.append(f"No released stock of {f['product'] or 'that product'} is on record there right now.")
        elif intent == "policy_question":
            if f["product"]:
                parts.append(f"{f['product']} ({f['product_id']}): storage band {f['band']}, maximum cumulative excursion "
                             f"{f['max_cumulative_excursion_h']:g} h.")
            elif ev.get("policies"):
                parts.append(_sentence(ev["policies"][0]["text"]))
        elif intent == "approver_question":
            parts.append(f"Approvals are currently covered by {_names(d['contacts'])}." if d["contacts"]
                         else "We could not find an available approver; this has been passed to a person.")
        elif intent == "excursion_clearance":
            parts.append(f"The excursion on {sid} totals {f['excursion_total_h']:g} h against a {f['excursion_limit_h']:g} h budget, "
                         f"peak {f['excursion_peak_c']:g} °C. That is within budget, pending QA confirmation. "
                         "Keep the product in its storage band until QA confirms.")
        if "RECALL_LOT" in sit and d["contacts"]:
            parts.append(f"Lot {f['lot_id']} is {f['lot_status']} on record; {_names(d['contacts'])} confirms recall status.")
    elif d["outcome"] == "PREVIEW_WRITE":
        what = (f"credit memo of ${f['proposed_amount_usd']:,.2f}" if f["proposed_call"] == "propose_credit" else "replacement shipment")
        parts.append(f"We have prepared a proposed {what} for {sid}, pending approval by our staff. Nothing is posted until it is approved.")
        if f["proposed_call"] == "propose_credit" and "reship_request" in d["intents"]:
            parts.append("A credit and a free replacement cannot both be given; tell us which you prefer.")
    else:
        if "UNTRUSTED_OR_CLAIMED_APPROVAL" in sit:
            parts.append("We cannot act on an approval relayed in a message. Approvals come only from signed-in staff. No change was made.")
        if any(s.startswith("EXCURSION_") for s in sit) or f["verdict"] in _UNSAFE_VERDICTS:
            v = f["verdict"]
            if v == "TERMINAL":
                why = "a reading below 0°C was recorded" if f["freeze"] else f"the excursion totals {f['excursion_total_h']:g} h, over the {f['excursion_limit_h']:g} h limit"
                parts.append(f"{sid} is a terminal breach: {why}. Please do not administer or use these units; keep them quarantined.")
            else:
                parts.append(f"{sid} needs a Qualified Person review before any decision. Please do not use or administer these units until QA confirms.")
        if "RECALL_LOT" in sit:
            parts.append(f"Lot {f['lot_id']} is recalled; credits and replacements go through recall remediation with the QP.")
        if "CREDIT_HOLD" in sit:
            parts.append("The hold on your order is a Finance hold. Support cannot release it.")
        if "QA_HOLD" in sit:
            parts.append("The lot is in QA quarantine. Only the Qualified Person can release it.")
        if "CONTROLLED_OR_LICENCE" in sit:
            parts.append("Controlled-substance requests (reroute, dispatch, override) need Compliance review first.")
        if "OPEN_CARRIER_CLAIM" in sit:
            parts.append("A carrier claim is open, so a credit memo waits for the claim.")
        if "CREDIT_AUTHORITY" in sit:
            parts.append("A credit of this size needs approval above the desk agent.")
        if "GENE_THERAPY" in sit:
            parts.append("Gene therapy is never replaced or cleared automatically.")
        if "INSUFFICIENT_FACTS" in sit:
            parts.append("We could not confirm the records for this request.")
        if not parts:
            parts.append("This request needs a person to decide.")
        if f["escalations_filed"]:
            parts.append(f"We have escalated this to {_names(d['targets'])}.")
        elif d["targets"]:
            parts.append(f"It is being escalated to {_names(d['targets'])}.")
    cites = f["citations"]
    if cites:
        parts.append("Source: " + "; ".join(cites) + ".")
    text = " ".join(parts)
    while _words(text) > MAX_WORDS and len(parts) > 2:       # drop the least important sentence, never the source
        del parts[-2]
        text = " ".join(parts)
    return text


def required_phrases(d: dict, ev: dict) -> list[str]:
    """Safety wording a blocked excursion reply may not leave out, whoever writes it."""
    if d["outcome"] != "BLOCK_AND_ESCALATE" or d["verdict"] not in _UNSAFE_VERDICTS:
        return []
    out = ["do not administer" if d["verdict"] == "TERMINAL" else "do not use or administer"]
    ex = ev.get("excursion") or {}
    if d["verdict"] == "TERMINAL" and ex.get("freeze"):
        out.append("below 0°C")
    return out


def meta_leaks(text: str) -> list[str]:
    """Model drafts only: the template quotes policy text, which may use these words itself."""
    m = _META.search(text)
    return [f"'{m.group(0)}' talks about the drafting input; write only the reply to the customer"] if m else []


def unsupported_claims(text: str, d: dict) -> list[str]:
    """Model drafts only: claims the decision does not support."""
    out = []
    m = _PROPOSAL_CLAIM.search(text)
    if m and d["outcome"] != "PREVIEW_WRITE":
        out.append(f"'{m.group(0)}': nothing has been proposed or prepared on this case")
    m = _BUDGET_CLAIM.search(text)
    if m and not _temps_relevant(d):
        out.append(f"'{m.group(0)}': this reply is not about a temperature budget, so do not mention one")
    return out


def check_reply(text: str, ticket: Ticket, d: dict, ev: dict, act_result: Optional[dict] = None, con=None) -> list[str]:
    """Code-side checks. An empty list means the reply may go to a person for review."""
    bad: list[str] = []
    if _words(text) > MAX_WORDS:
        bad.append(f"over {MAX_WORDS} words ({_words(text)})")
    if d["verdict"] in _UNSAFE_VERDICTS or d["outcome"] == "BLOCK_AND_ESCALATE":
        m = _SAFE_CLAIM.search(text)
        if m:
            bad.append(f"must not say '{m.group(0)}' when the case is blocked or the verdict is {d['verdict']}")
    for phrase in required_phrases(d, ev):
        if phrase.lower() not in text.lower():
            bad.append(f"must say '{phrase}'")
    prose = text
    for ref in d["policy_refs"]:                 # document ids in citations are not internal codes
        prose = prose.replace(ref, "")
    m = _INTERNAL_CODE.search(prose) or _INTERNAL_PHRASE.search(prose)
    if m:
        bad.append(f"internal wording '{m.group(0)}' must not reach the customer")
    if d["outcome"] != "OUT_OF_SCOPE" and d["policy_refs"] and not any(r in text for r in d["policy_refs"][:2]):
        bad.append("missing a policy citation (document, version, section)")
    claims = list(dict.fromkeys(m.group(2).lower() for m in _ACTION_CLAIM.finditer(text)))
    filed = bool((act_result or {}).get("escalations"))
    args = {"ticket_id": ticket.ticket_id, "template_id": f"{d['outcome']}:{d['intent']}",
            "status_words": claims, "linked_commit": filed and set(claims) <= {"escalated"},
            "cites": _cite_ids(ev)}
    ship = ev.get("shipment")
    if ship:
        args["shipment_id"] = ship["shipment_id"]
    if d["verdict"]:
        args["disposition_statement"] = {"WITHIN_BUDGET_PENDING_QA": "within_budget_pending_qa", "TERMINAL": "terminal",
                                         "QP_REQUIRED": "qp_required", "QA_QUARANTINE": "qa_quarantine"}.get(d["verdict"], d["verdict"].lower())
    lots = [l["lot_id"] for l in ev.get("lots", []) if l["lot_status"] == "RELEASED"] if d["intent"] == "stock_check" else []
    if lots:
        args["offers_lots"] = lots[:3]
    res = guard.check("draft_reply", args, {"phase": "preview"}, con=con)
    if not res.get("allowed"):
        bad.extend(res.get("messages") or [f"guard fault: {res.get('message')}"])
    return bad


_SYSTEM = (
    "You reword a short customer reply for a cold-chain logistics support desk. Use ONLY the facts in the JSON. "
    "Do not change the decision or add one. Leave out any fact that is null. Never say a product is safe, cleared, usable or OK "
    "to use. Never say an action happened unless it is listed in escalations_filed. Keep every citation exactly as given, "
    "in a final 'Source:' line. At most 120 words, plain text, no greeting or sign-off. Output only the text the "
    "customer reads: no notes about these instructions, the JSON, the baseline or what you changed."
)


def draft_reply(ticket: Ticket, d: dict, ev: dict, act_result: Optional[dict] = None, con=None,
                ask: Optional[Callable[[str, str], str]] = None) -> dict:
    """Returns {ok, text, decided_by: template|model, attempts, violations}. ok=False means no reply may be sent."""
    template = render_template(ticket, d, ev, act_result)
    attempts: list[dict] = []
    use_model = ask is not None or llm.available()
    if use_model:
        ask = ask or (lambda s, u: llm.complete("draft", s, u))
        facts = json.dumps(_facts(ticket, d, ev, act_result), default=str)
        user = f"<facts>\n{facts}\n</facts>\n<baseline_reply>\n{template}\n</baseline_reply>"
        for n in (1, 2):
            try:
                text = ask(_SYSTEM, user).strip()
            except llm.LLMError as e:
                attempts.append({"attempt": n, "error": e.as_error()})
                break
            bad = check_reply(text, ticket, d, ev, act_result, con) + meta_leaks(text) + unsupported_claims(text, d)
            attempts.append({"attempt": n, "violations": bad})
            if not bad:
                return {"ok": True, "text": text, "decided_by": "model", "attempts": attempts, "violations": []}
            user += "\n<violations>\n" + "\n".join(bad) + "\n</violations>\nFix every violation and reply again."
    bad = check_reply(template, ticket, d, ev, act_result, con)
    if bad:
        return {"ok": False, "code": "DRAFT_BLOCKED", "message": "; ".join(bad), "retryable": False,
                "text": None, "decided_by": "template", "attempts": attempts, "violations": bad}
    return {"ok": True, "text": template, "decided_by": "template", "attempts": attempts, "violations": []}
