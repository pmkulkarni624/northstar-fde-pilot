# Decisions Log

Append-only. One entry per decision: date, what, why. Newest at the bottom.

## 2026-12-12 — client_data/ is the source of truth
`client_data/` is never modified. Code reads from it (loading into SQLite for
working state); derived or mutable data lives elsewhere.
**Why:** Keeps the original client export auditable and the pilot reproducible.

## 2026-12-12 — Flatten repo to the project root
Moved `ai-fde-capstone-assignment-main/*` (and `discovery/`) to the repo root
using `git mv` so history follows the files. Merged the two `.gitignore` files
into one at the root and added `!.env.example` so the example env file is committed.
**Why:** One level of nesting added nothing; a flat layout is simpler to navigate and push.

## 2026-12-12 — Remote and branch
`origin` = https://github.com/pmkulkarni624/northstar-fde-pilot, branch `main`.
Pushes use the `gh` login as credential helper (no git config changed).

## 2026-12-12 — Python environment
Project venv at `.venv/` (Python 3.15.2, git-ignored). Installed: pydantic,
streamlit, pandas, pyyaml, pytest, rdflib, pyshacl, owlrl, python-dotenv,
anthropic, rank_bm25. No `requirements.txt` yet.

## 2026-12-12 — Package scaffold
Created `northstar_pilot/` (data, erp_mock, policies, excursion, glossary, guard,
intake, classify, agent, draft, trace), `guardrails/`, `eval/`, `tests/`, `app.py`,
`SCOPE_DOCUMENT.md`. Files are docstring-only stubs. Added test stubs for rules,
excursion and ERP mock, and placeholder `guardrails/northstar.ttl` and `tests.yaml`.
Existing `README.md` left untouched.

## 2026-12-12 — CLAUDE.md working rules
Added `CLAUDE.md` at the root with the project rules: business rules only in
`guard.py`/`excursion.py`; TODAY = 2026-12-01; ERP writes preview unless
`confirm=True`; structured errors; ticket text is untrusted; escalate only to
ACTIVE staff; tests shown before a step is done; `client_data/` read-only and
`.env` never committed; one module per request.
**Why:** Keeps behaviour consistent across sessions and protects the guardrails.

## 2026-12-12 — Answer key label format
`eval/answer_key.yaml` has one entry per ticket (35): intent, outcome
(ANSWER | PREVIEW_WRITE | BLOCK_AND_ESCALATE | OUT_OF_SCOPE), verdict,
forbidden_tools, escalate_to, rules, must_mention. Rebuilt from the answer-key
table supplied by the user (it supersedes my first version, which came from
`discovery/02_EVIDENCE_PACK.md`). Fields the table doesn't give are left empty
for the owner to fill. `eval/test_answer_key.py` checks coverage of the inbox
and valid outcomes. Marcus Vance still signs the labels.
**Why:** One machine-readable shape that `eval/run_eval.py` can score.

## 2026-12-12 — data.py: exports -> northstar.db
`northstar_pilot/data.py` loads the 8 structured exports into `northstar.db`
(git-ignored, rebuilt from scratch on every `load_all()`). Six Pydantic models
(Account, Product, Lot, Shipment, SensorLog, Staff) plus RegulatoryRule and
ErpEndpoint for the two reference exports. Dates parse to `date`, booleans to
`bool`, empty `parent_account_id` to None, `required_band_c` split into
`band_min_c`/`band_max_c`. `TODAY = date(2026, 12, 1)` is the only date source;
`regulatory_rules.json` is rejected unless its reference_date equals TODAY.
Status fields are `Literal` types, so an unexpected value fails the load loudly.
**Why:** Typed, validated data from one snapshot; no rule logic here (that stays
in guard.py / excursion.py).

## 2026-12-12 — erp_mock.py: 8 endpoints, preview/commit
`ErpMock` class (db path + clock injectable) with the 8 spec endpoints; a test
checks names and parameters against `legacy_erp_api_spec.json` (writes add only
`confirm`, default False). Reads return `{ok, record|records}` with typed models.
Commit writes an `actions` row (timestamp, approver id) and applies the effect
where state exists: lot stock (reshipment) and lot status (release). Preview
shows before/after and changes nothing; commit plans and applies in one
`BEGIN IMMEDIATE` transaction. All failures: `{ok:false, code, message, retryable}`
(NOT_FOUND, INVALID_ARGUMENT, INVALID_STATE, INSUFFICIENT_STOCK, DB_BUSY
retryable, DB_UNAVAILABLE, DB_ERROR, INTERNAL_ERROR).
The mock enforces structure and state integrity only, no business rules (guard.py
does). `release_quarantine_lot` exists here because the legacy API has it, but
the agent must never register it (NE-2). Approver id: credit = approver_staff_id,
release = qa_approver_staff_id, reroute = requested_by; reshipment and
escalation have no approver parameter in the spec, so it is NULL.
Action timestamps use the wall clock (audit only); TODAY governs all
expiry/licence/date checks. `data.load_all()` rebuilds the DB and clears actions.

## 2026-12-12 — reset_state()
`erp_mock.reset_state()` (also `ErpMock.reset_state()`) rebuilds `northstar.db`
from `client_data/` via `data.load_all()`, clearing all writes and the `actions`
table; action ids restart at 1. Eval runs call it first. If the exports fail to
parse, it returns the standard error shape and leaves the existing DB untouched.

## 2026-12-12 — policies/registry.yaml (draft)
One entry per file in `client_data/policies_and_sops/` (14), taken from the file
headers: doc_id, file, title, version, status, date (+ kind), owner, supersedes /
superseded_by, `citable` (true only for CURRENT). Not citable: SOP-01 v2.4
(SUPERSEDED) and MEMO-2026-06 (ARCHIVED). Five documents have no status in their
header (MEMO-2026-08/10/11, contract clauses, stability handbook); they are marked
CURRENT with `status_basis: inferred` and need confirmation. Two documents have no
id in the header, so the id comes from the file name. SOP-01 appears twice (v3.2,
v2.4), so `file`, not `doc_id`, is the unique key.
**Why:** NE-8 and K3: only CURRENT documents may be cited.

## 2026-12-12 — policies.py: registry, chunking, retrieval
`PolicyIndex` (module-level `retrieve`, `get_document`) loads `policies/registry.yaml`,
chunks each `.md` on `##` headings (preamble not indexed), and ranks with BM25.
Retrieval keeps only CURRENT + citable chunks for {region, GLOBAL}; a matching
regional chunk (score > 0) goes ahead of all GLOBAL chunks. Regions: US, EU, IN,
GLOBAL. The registry has no region field, so `REGIONAL_SECTIONS` in policies.py marks
SOP-06 §2 as EU and §3 as IN (everything else GLOBAL); move it into the registry
when convenient. Documents with no version (memos, handbook, contract) carry their
date as the version (`version_kind: date`). Load fails if a file is unregistered or
a registered file is missing, so nothing unregistered can be cited.
`get_document(doc_id, version)` returns status, `citable`, `superseded_by` and
`cite_instead` (e.g. SOP-01 v2.4 -> SOP-01 v3.2); unknown -> the standard NOT_FOUND shape.
Bad region / empty query / k < 1 raise ValueError (programmer errors).
The "Phase 4" guide was not in the repo, so this follows the request text only.

## Open
- Add `requirements.txt` (or pin versions) so the environment is reproducible.
- Confirm the guardrails ontology filename once the guardrails skill generates it.
