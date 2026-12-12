# guardrails/: the starter build of the guard

Pilot-grade guard for the Northstar pilot: the rules, the facts they read and the tests that prove them.
Design source: `docs/guardrails_observability.md` (rule ids GR-00 to GR-34). Business rules live in
`shapes.ttl`; the Python in this folder only converts a proposed action and reports the result.

## Run it
```
python3 -m venv .venv && .venv/bin/pip install -r guardrails/requirements.txt pytest
.venv/bin/python guardrails/run_tests.py        # every block and allow test, plus coverage table
.venv/bin/python guardrails/eval_guard.py       # four counts, per rule and per never-event
.venv/bin/python guardrails/build_map.py        # regenerate map.ttl after an export or registry change
.venv/bin/python -m pytest tests/test_guardrails.py
```

## Files and owners
| File | What it is | Owner at Northstar |
|---|---|---|
| `glossary.ttl` | Dictionary: confused words mapped to one concept (SKOS) | Vikram Nair; QA terms: Dr. Marcus Vance |
| `ontology.ttl` | Blueprint: families that carry rules; licence is **not** inherited | FDE, signed by Dr. Marcus Vance |
| `map.ttl` | Real facts, generated from `client_data/` and `policies/registry.yaml` by `build_map.py`; carries `map_version` | Vikram Nair (refresh) |
| `shapes.ttl` | Bouncer: one SHACL shape per rule (when / look for / then say) | Dr. Marcus Vance signs all; Rachel Goldstein GR-16..22; Tobias Becker GR-05..07, GR-23 |
| `tests.yaml` | Per rule: a must-block and a must-allow case from real ids, plus dictionary tests | FDE |
| `guard.py` | `validate_action(tool, args, context)`, fail-closed, plus `resolve_terms` | FDE |
| `run_tests.py`, `eval_guard.py` | Test table and guard eval (missed blocks, false blocks) | FDE |

## How a check works
1. The proposed action becomes a small RDF node; any field not in the tool schema becomes an `unknownField` (GR-00).
2. It joins the cached map (reasoner already applied at start-up) and is validated against `shapes.ttl`.
3. Each violation message starts with its rule id; the decision lists them. Any guard error means blocked (`GUARD_UNAVAILABLE`).

## Limits (write these to the client)
1. It does not keep itself current: a named owner refreshes `map.ttl`; writes re-check live facts at commit.
2. It does not replace the model: reading the ticket and wording the reply stay with the agent.
3. It only knows the 35 rules written. SLAs, PRD-104 "QA sign-off > 3 h" and PRD-403 "Medical Director" are not covered (Q11).
4. It checks actions, not words: a promise typed freely into a chat reply needs its own check.

## Known simplifications in this starter
- Excursion checks (GR-09..14) read the sensor facts directly. Step 5.5 adds `excursion.py`; a cross-check test will assert both agree.
- `requires_approval_by` is empty here; it comes from `find_approver` (Step 5.7).
- Ledger totals, recall-return records, Finance clearance and QA approval records are context the workflow looks up; the tests supply them.
- Open questions Q10, Q11, Q12, Q13, Q30 are treated as blocking (see the rule messages).
