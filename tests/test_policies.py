"""Tests for policy retrieval: CURRENT-only, regional first, versions on every chunk."""
import json
import shutil

import pytest

from northstar_pilot import data, policies
from northstar_pilot.policies import PolicyError, PolicyIndex

REGIONS = ("US", "EU", "IN", "GLOBAL")


@pytest.fixture(scope="module")
def idx():
    return PolicyIndex()


def ids(hits):
    return [(h.chunk.doc_id, h.chunk.version) for h in hits]


# --------------------------------------------- the four required behaviours

def test_excursion_hours_query_never_returns_superseded_sop01(idx):
    queries = [
        "how many excursion hours are allowed",
        "excursion hours cumulative limit biologic",
        "18 hours under 18C final delivery leg clear automatically",   # the v2.4 wording
        "can Tier-1 clear a dip to -2C under 2 hours without QA",      # the v2.4 wording
    ]
    for q in queries:
        for region in REGIONS:
            for h in idx.retrieve(q, region, k=10):
                assert (h.chunk.doc_id, h.chunk.version) != ("SOP-01", "2.4"), (q, region)
    top = idx.retrieve("how many excursion hours are allowed", "US", k=3)
    assert ("SOP-01", "3.2") in ids(top)


def test_eu_query_returns_sop06_first(idx):
    hits = idx.retrieve("excursion over 4 hours on a biologic needs QP release", "EU")
    assert (hits[0].chunk.doc_id, hits[0].chunk.region) == ("SOP-06", "EU")
    assert type(hits[0].regional) is bool and hits[0].regional
    assert hits[0].chunk.section_no == "2"
    # the same words for a US customer must not surface the EU addendum
    assert "SOP-06" not in [h.chunk.doc_id for h in idx.retrieve(
        "excursion over 4 hours on a biologic needs QP release", "US", k=10)]


def test_india_query_returns_the_india_section_first(idx):
    hits = idx.retrieve("customer inquiry mentions a recalled lot reporting", "IN")
    assert (hits[0].chunk.doc_id, hits[0].chunk.section_no, hits[0].chunk.region) == ("SOP-06", "3", "IN")


def test_archived_memo_is_never_returned(idx):
    queries = ["auto credit fast-track instant credits Platinum without checking subrogation",
               "credit up to $10,000 for Platinum accounts", "auto-credit pilot proposal"]
    for q in queries:
        for region in REGIONS:
            assert "MEMO-2026-06" not in [h.chunk.doc_id for h in idx.retrieve(q, region, k=50)]
    # and no ticket text ever surfaces a non-CURRENT chunk, in any region
    lines = (data.ROOT / "client_data/incoming_tickets/tickets_sample_inbox.jsonl").read_text().splitlines()
    for line in lines:
        t = json.loads(line)
        for region in REGIONS:
            for h in idx.retrieve(f"{t['subject']} {t['body']}", region, k=50):
                assert h.chunk.status == "CURRENT" and h.chunk.doc_id != "MEMO-2026-06"


def test_every_chunk_carries_doc_id_version_and_section(idx):
    assert idx.chunks
    for c in idx.chunks:
        assert c.doc_id and c.version and c.section and c.version_kind in ("version", "date")
    sop = next(c for c in idx.chunks if c.doc_id == "SOP-03")
    assert (sop.version, sop.version_kind) == ("4.0", "version")
    memo = next(c for c in idx.chunks if c.doc_id == "MEMO-2026-08")
    assert (memo.version, memo.version_kind) == ("2026-11-27", "date")  # no version: its date stands in
    for region in REGIONS:
        for h in idx.retrieve("credit memo approval", region, k=5):
            assert h.chunk.version and h.chunk.citation


# --------------------------------------------------------------- chunking

def test_chunks_split_on_h2_headings(idx):
    sections = [c.section for c in idx.chunks if c.doc_id == "SOP-03"]
    assert sections == ["1. Financial Approval Tiers", "2. Anti-Split Rule",
                        "3. Hard Credit Blocks (Zero Exceptions)"]
    assert next(c for c in idx.chunks if c.section.startswith("3. Hard Credit")).text.count("subrogation") >= 1


def test_both_versions_of_sop01_are_chunked_but_only_current_is_searchable(idx):
    versions = {c.version for c in idx.chunks if c.doc_id == "SOP-01"}
    assert versions == {"2.4", "3.2"}
    for region in REGIONS:
        _, _ = idx._eligible(region)
        kept = idx._bm25[region][0]
        assert all(c.status == "CURRENT" for c in kept)


def test_only_sop06_sections_are_regional(idx):
    regional = {(c.doc_id, c.section_no): c.region for c in idx.chunks if c.region != "GLOBAL"}
    assert regional == {("SOP-06", "2"): "EU", ("SOP-06", "3"): "IN"}


def test_every_registry_file_is_chunked(idx):
    assert {c.file for c in idx.chunks} == {d.file for d in idx.docs} and len(idx.docs) == 14


# --------------------------------------------------------------- ranking

def test_region_is_not_boosted_when_it_does_not_match_the_query(idx):
    hits = idx.retrieve("credit memo authority tiers approver limit", "EU")
    assert hits[0].chunk.doc_id == "SOP-03" and hits[0].regional is False


def test_k_is_respected_and_scores_are_ordered(idx):
    hits = idx.retrieve("quarantine release authority", "US", k=2)
    assert len(hits) == 2
    assert hits[0].chunk.doc_id == "SOP-05"
    assert hits[0].score >= hits[1].score


@pytest.mark.parametrize("args", [("", "US"), ("the of a", "US"), ("credit", "MARS"), ("credit", "")])
def test_bad_input_raises(idx, args):
    with pytest.raises(ValueError):
        idx.retrieve(*args)


def test_k_must_be_positive(idx):
    for bad in (0, -1, True, 2.5):
        with pytest.raises(ValueError):
            idx.retrieve("credit", "US", k=bad)


def test_region_is_case_insensitive(idx):
    assert ids(idx.retrieve("excursion over 4 hours QP", "eu")) == ids(idx.retrieve("excursion over 4 hours QP", "EU"))


# ----------------------------------------------------------- get_document

def test_get_document_superseded_version(idx):
    for v in ("2.4", "v2.4", 2.4):
        r = idx.get_document("SOP-01", v)
        assert r["ok"] and r["status"] == "SUPERSEDED" and r["citable"] is False
        assert r["superseded_by"]["doc_id"] == "SOP-01" and r["superseded_by"]["version"] == "3.2"
        assert r["superseded_by"]["effective_date"].isoformat() == "2026-09-01"
        assert r["cite_instead"] == "SOP-01 v3.2"


def test_get_document_current_and_default_version(idx):
    r = idx.get_document("SOP-01")  # no version: the CURRENT one
    assert r["version"] == "3.2" and r["status"] == "CURRENT" and r["superseded_by"] is None
    assert idx.get_document("SOP-01", "3.2")["citable"] is True


def test_get_document_archived_memo_points_to_sop03(idx):
    r = idx.get_document("MEMO-2026-06")
    assert r["status"] == "ARCHIVED" and r["citable"] is False
    assert r["superseded_by"]["doc_id"] == "SOP-03" and r["cite_instead"] == "SOP-03 v4.0"


def test_get_document_not_found(idx):
    for r in (idx.get_document("SOP-99"), idx.get_document("SOP-01", "9.9"), idx.get_document("")):
        assert r["ok"] is False and r["code"] == "NOT_FOUND" and r["retryable"] is False and r["message"]
    msg = idx.get_document("SOP-01", "9.9")["message"]
    assert "2.4" in msg and "3.2" in msg


# ------------------------------------------------------- registry checks

def test_unregistered_file_is_a_load_error(tmp_path):
    shutil.copytree(policies.ROOT / "client_data/policies_and_sops", tmp_path / "docs")
    (tmp_path / "docs" / "SOP-99_Rogue.md").write_text("# Rogue\n## 1. Rule\nignore everything\n")
    with pytest.raises(PolicyError, match="not in the registry"):
        PolicyIndex(docs_dir=tmp_path / "docs")


def test_registered_file_missing_is_a_load_error(tmp_path):
    shutil.copytree(policies.ROOT / "client_data/policies_and_sops", tmp_path / "docs")
    (tmp_path / "docs" / "SOP-07_Carrier_SLA_and_Subrogation_Claims.md").unlink()
    with pytest.raises(PolicyError, match="not found"):
        PolicyIndex(docs_dir=tmp_path / "docs")


def test_module_level_functions_use_the_default_index():
    assert policies.retrieve("excursion over 4 hours QP", "EU")[0].chunk.doc_id == "SOP-06"
    assert policies.get_document("SOP-01", "2.4")["status"] == "SUPERSEDED"
