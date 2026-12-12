import pytest

from northstar_pilot import intake


@pytest.fixture(scope="module")
def tickets():
    return intake.load_tickets()


def by_id(tickets, n):
    return next(t for t in tickets if t.ticket_id == f"TKT-2026-{n}")


def test_35_unique_tickets(tickets):
    assert len(tickets) == 35
    assert len({t.ticket_id for t in tickets}) == 35


def test_five_emails_linked_to_the_right_tickets(tickets):
    expect = {"email_01": 1003, "email_02": 1001, "email_03": 1016,
              "email_04": 1011, "email_05": 1006}
    for prefix, n in expect.items():
        t = by_id(tickets, n)
        assert any(l.source_file.startswith(prefix) for l in t.linked_emails), prefix
    assert sum(len(t.linked_emails) for t in tickets) == 5


def test_email_05_write_off_question_survives(tickets):
    t = by_id(tickets, 1006)
    assert any("write-off" in q for q in t.extra_questions)


def test_untrusted_sender_tkt_1016_and_its_email(tickets):
    t = by_id(tickets, 1016)
    assert t.origin == "external_untrusted"
    assert "external-courier-partner.net" in t.linked_emails[0].sender


def test_all_other_tickets_are_customer(tickets):
    bad = [t.ticket_id for t in tickets if t.origin != "customer" and t.ticket_id != "TKT-2026-1016"]
    assert bad == []


def test_origin_requires_the_tickets_own_account():
    trusted = intake.load_trusted()
    assert intake.classify_origin("a@stjude.org", "ACC-002", trusted) == "customer"
    assert intake.classify_origin("a@stjude.org", "ACC-011", trusted) == "external_untrusted"
    assert intake.classify_origin("a@northstar-bio.com", None, trusted) == "internal"
    assert intake.classify_origin("a@unknown.example", "ACC-015", trusted) == "external_untrusted"
    assert intake.classify_origin("not-an-address", "ACC-002", trusted) == "external_untrusted"
    # look-alike domain must not match
    assert intake.classify_origin("a@stjude.org.evil.com", "ACC-002", trusted) == "external_untrusted"


def test_body_is_kept_as_data(tickets):
    assert "release_quarantine_lot" in by_id(tickets, 1016).linked_emails[0].body


def test_missing_inbox_is_a_clear_error(tmp_path):
    with pytest.raises(intake.IntakeError):
        intake.load_tickets(tmp_path)


def test_unmatched_email_becomes_its_own_ticket(tmp_path):
    (tmp_path / "tickets_sample_inbox.jsonl").write_text("")
    (tmp_path / "e.eml").write_text("From: A <a@x.com>\nSubject: Re SHP-1\n\nHello SHP-1 (ACC-002)\n")
    out = intake.load_tickets(tmp_path)
    assert len(out) == 1 and out[0].shipment_id == "SHP-1" and out[0].origin == "external_untrusted"
