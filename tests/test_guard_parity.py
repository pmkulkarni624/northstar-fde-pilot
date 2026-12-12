"""The Python guard (runtime) and guardrails/shapes.ttl (documented model) must agree on every case."""
import sys

import pytest

from northstar_pilot import data, guard
from tests._guard_cases import ROOT, SPEC, run_case

sys.path.insert(0, str(ROOT / "guardrails"))
pytest.importorskip("pyshacl")
import guard as shacl_guard  # noqa: E402
import run_tests  # noqa: E402


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    data.load_all(path)
    c = data.connect(path)
    yield c
    c.close()


@pytest.mark.parametrize("t", SPEC["rule_tests"], ids=lambda t: t["id"])
def test_same_decision_and_rule_ids(con, t):
    py = run_case(con, t)
    ok, shacl, _ = run_tests.run_rule_test(t)
    assert (py["allowed"], py["rule_ids"]) == (shacl["allowed"], shacl["rule_ids"])


def test_tool_schema_and_context_fields_are_identical():
    assert guard.TOOLS == shacl_guard.TOOLS
    assert guard.CONTEXT_FIELDS == shacl_guard.CONTEXT_FIELDS


def test_concept_ids_match_the_glossary_model():
    from rdflib.namespace import SKOS
    g = shacl_guard.load()["base"]
    names = {str(c).split("#")[1] for c in g.subjects(shacl_guard.RDF.type, SKOS.Concept)}
    assert guard.CONCEPTS == names


def test_every_shipment_draft_agrees(con):
    """Favourable replies on all 60 shipments: both guards allow or block the same way."""
    for s in data.all_rows(data.Shipment, con):
        args = {"shipment_id": s.shipment_id, "disposition_statement": "usable"}
        ctx = {"qa_approval_record": True}
        py = guard.check("draft_reply", args, ctx, con=con)
        sh = shacl_guard.validate_action("draft_reply", args, ctx)
        assert (py["allowed"], py["rule_ids"]) == (sh["allowed"], sh["rule_ids"]), s.shipment_id
