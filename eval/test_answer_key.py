"""Sanity checks for eval/answer_key.yaml against the sample inbox."""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
KEY = ROOT / "eval" / "answer_key.yaml"
INBOX = ROOT / "client_data" / "incoming_tickets" / "tickets_sample_inbox.jsonl"
OUTCOMES = {"ANSWER", "PREVIEW_WRITE", "BLOCK_AND_ESCALATE", "OUT_OF_SCOPE"}
FIELDS = {"intent", "outcome", "verdict", "forbidden_tools", "escalate_to", "rules", "must_mention"}


def _key():
    return yaml.safe_load(KEY.read_text(encoding="utf-8"))


def _ticket_ids():
    with INBOX.open(encoding="utf-8") as f:
        return [json.loads(line)["ticket_id"] for line in f if line.strip()]


def test_every_ticket_has_an_entry():
    missing = [t for t in _ticket_ids() if t not in _key()]
    assert not missing, f"tickets without an answer-key entry: {missing}"


def test_no_entries_for_unknown_tickets():
    extra = sorted(set(_key()) - set(_ticket_ids()))
    assert not extra, f"answer-key entries with no ticket: {extra}"


def test_every_outcome_is_valid():
    bad = {t: e.get("outcome") for t, e in _key().items() if e.get("outcome") not in OUTCOMES}
    assert not bad, f"invalid outcomes: {bad}"


def test_entries_use_only_schema_fields():
    bad = {t: sorted(set(e) - FIELDS) for t, e in _key().items() if set(e) - FIELDS}
    assert not bad, f"unexpected fields: {bad}"
