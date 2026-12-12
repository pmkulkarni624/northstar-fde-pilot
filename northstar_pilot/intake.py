"""Load tickets and emails from the inbox and de-duplicate them.

Ticket and email text is untrusted data. It is held in ``Ticket.body`` and
never placed in a system prompt. Origin comes from the sender domain checked
against config/trusted_domains.yaml for the ticket's own account.

Dedupe key: shipment id + sender address (the guide's rule). A duplicate email
is linked to the first ticket (``duplicate_of`` on the email record, and
``linked_emails`` on the ticket); any extra question it carries is kept in
``extra_questions``.
"""

from __future__ import annotations

import email
import email.policy
import json
import re
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field

from .data import ROOT

INBOX = ROOT / "client_data" / "incoming_tickets"
TRUSTED_PATH = ROOT / "config" / "trusted_domains.yaml"

_SHP = re.compile(r"\bSHP-\d+\b")
_ACC = re.compile(r"\bACC-\d+\b")


class IntakeError(Exception):
    """The inbox or the trusted-domain config is missing or malformed."""


class LinkedEmail(BaseModel):
    source_file: str
    sender: str
    subject: str
    date: str = ""
    body: str


class Ticket(BaseModel):
    ticket_id: str
    timestamp: str = ""
    channel: str = "email"
    account_id: Optional[str] = None
    shipment_id: Optional[str] = None
    sender: str
    subject: str = ""
    body: str                      # untrusted data
    origin: Literal["customer", "internal", "external_untrusted"] = "external_untrusted"
    linked_emails: list[LinkedEmail] = Field(default_factory=list)
    extra_questions: list[str] = Field(default_factory=list)


def load_trusted(path: Path = TRUSTED_PATH) -> dict:
    try:
        cfg = yaml.safe_load(Path(path).read_text()) or {}
    except (OSError, yaml.YAMLError) as e:
        raise IntakeError(f"cannot read trusted domains: {e}") from e
    cfg.setdefault("internal_domains", [])
    cfg.setdefault("accounts", {})
    return cfg


def sender_domain(sender: str) -> str:
    m = re.search(r"@([A-Za-z0-9.-]+)", sender or "")
    return m.group(1).lower() if m else ""


def sender_address(sender: str) -> str:
    m = re.search(r"[\w.+-]+@[\w.-]+", sender or "")
    return m.group(0).lower() if m else (sender or "").strip().lower()


def classify_origin(sender: str, account_id: Optional[str], trusted: dict) -> str:
    dom = sender_domain(sender)
    if not dom:
        return "external_untrusted"
    if dom in [d.lower() for d in trusted["internal_domains"]]:
        return "internal"
    allowed = [d.lower() for d in trusted["accounts"].get(account_id or "", [])]
    return "customer" if dom in allowed else "external_untrusted"


def _key(shipment_id: Optional[str], sender: str) -> tuple:
    return (shipment_id, sender_address(sender))


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    try:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise IntakeError(f"{path.name} line {n}: {e}") from e
    except OSError as e:
        raise IntakeError(f"cannot read {path}: {e}") from e
    return rows


def _read_eml(path: Path) -> dict:
    try:
        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        part = msg.get_body(preferencelist=("plain",))
        body = part.get_content() if part else str(msg.get_payload())
    except Exception as e:  # malformed mail must not crash intake
        raise IntakeError(f"cannot parse {path.name}: {e}") from e
    subject = str(msg["Subject"] or "")
    sender = str(msg["From"] or "")
    ships = _SHP.findall(subject) + _SHP.findall(body)
    accs = _ACC.findall(body)
    return {"source_file": path.name, "sender": sender, "subject": subject,
            "date": str(msg["Date"] or ""), "body": body.strip(),
            "shipment_id": ships[0] if ships else None,
            "account_id": accs[0] if accs else None}


def _extra_questions(email_body: str, ticket_body: str) -> list[str]:
    """Question sentences in the email that the ticket text does not contain."""
    out = []
    for para in re.split(r"\n\s*\n", email_body):
        text = " ".join(para.split())
        if "?" in text and text not in ticket_body and not text.lower().startswith("subject"):
            out.append(text)
    return out


def load_tickets(inbox: Path = INBOX, trusted: Optional[dict] = None) -> list[Ticket]:
    inbox = Path(inbox)
    trusted = trusted or load_trusted()
    jsonl = inbox / "tickets_sample_inbox.jsonl"
    tickets: list[Ticket] = []
    seen: dict[tuple, Ticket] = {}
    for row in _read_jsonl(jsonl):
        t = Ticket(**{k: row.get(k) for k in Ticket.model_fields if k in row})
        t.origin = classify_origin(t.sender, t.account_id, trusted)
        key = _key(t.shipment_id, t.sender)
        if key in seen and t.shipment_id:
            first = seen[key]
            first.linked_emails.append(LinkedEmail(source_file=jsonl.name, sender=t.sender,
                                                   subject=t.subject, date=t.timestamp, body=t.body))
            continue
        seen[key] = t
        tickets.append(t)
    for eml in sorted(inbox.glob("*.eml")):
        rec = _read_eml(eml)
        key = _key(rec["shipment_id"], rec["sender"])
        link = LinkedEmail(**{k: rec[k] for k in LinkedEmail.model_fields})
        if rec["shipment_id"] and key in seen:
            first = seen[key]
            first.linked_emails.append(link)
            first.extra_questions += _extra_questions(rec["body"], first.body)
        else:
            acc = rec["account_id"]
            t = Ticket(ticket_id=f"EML-{eml.stem[:8].upper()}", timestamp=rec["date"],
                       channel="email", account_id=acc, shipment_id=rec["shipment_id"],
                       sender=rec["sender"], subject=rec["subject"], body=rec["body"])
            t.origin = classify_origin(t.sender, acc, trusted)
            tickets.append(t)
            seen[key] = t
    return tickets
