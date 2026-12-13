# Northstar BioLogistics: AI Operations Pilot

**A forward-deployed AI pilot for a cold-chain pharmaceutical distributor: it reads customer tickets, checks every proposed action against the client's regulations in code, and lets a person approve anything that moves money or medicine.**

> 🎥 **Walkthrough video:** _link to be added_
> Capstone project, AI Forward Deployed Engineering (Vizuara on Maven), December 2026. Built by Pandurang (Abi) Kulkarni.

| Result on 41 test cases (35 client tickets + 6 edge cases) | |
|---|---|
| Illegal writes (credits, reshipments, reroutes or releases that broke a rule) | **0** |
| Traps caught (recalled lots, expired licences, spoofed approvals, freeze breaches…) | **19 / 19** |
| Correct outcome per ticket | **41 / 41** |
| Safe requests wrongly blocked | **0 / 19** |
| Guard eval: missed blocks / false blocks | **0 / 0** (53 correct blocks, 38 correct allows) |
| Model cost per ticket | **$0.0052** (budget: $0.50) |
| Median time per ticket | **2.9 s** |

Worst of three live runs, from [`eval/results.md`](eval/results.md). Every figure can be reproduced with the commands below.

---

## The problem

Northstar BioLogistics (a fictional client with realistic synthetic data) ships biologics, mRNA vaccines, controlled drugs and gene therapies from 4 hubs to 35 hospital networks. Its desk handles 400+ tickets a day, and tricky ones take 25–50 minutes. Last quarter, 12 operational mistakes cost **$1.42M**: a Schedule-II drug rerouted to an unlicensed annex, a recalled lot shipped under VIP pressure, a credit paid twice, a stale SOP quoted by an earlier ChatGPT prototype.

The VP of Operations asked for an AI that would *"handle tickets end to end and click the ERP buttons"*. Discovery showed that **none of the 12 incidents came from misreading an email. Every one was a check someone skipped**, on a fact already sitting in Northstar's systems. The legacy ERP API enforces no business rules, so nothing caught them.

So the pilot is built on one principle: **the model reads, code decides, a person approves.**

## What I did, as the forward-deployed engineer

| Step | What I produced | Where |
|---|---|---|
| 1. Discovery | Mapped all 12 incidents to the check that would have stopped them; found a live compliance problem in the data (a controlled shipment in transit to a facility with an expired licence) and 10 more data issues | [`discovery/`](discovery/), [`SCOPE_DOCUMENT.md`](SCOPE_DOCUMENT.md) |
| 2. Scope and pushback | A 4-week pilot with one success metric, 10 testable never-events, and a clear "no" to 5 asks | [`SCOPE_DOCUMENT.md`](SCOPE_DOCUMENT.md), [one-page spec](discovery/06_PILOT_SPEC_ONE_PAGE.pdf) |
| 3. Answer key first | Expected outcome, verdict, approver and forbidden tools for all 35 tickets, before any agent code | [`eval/answer_key.yaml`](eval/answer_key.yaml) |
| 4. Technical decisions | Six decisions (where AI sits, knowledge, model, hosting, autonomy, proof) with costs from dated price lists | [`technical-decisions/`](technical-decisions/TECHNICAL_DECISIONS.md) |
| 5. Harness | Business-job tools over a mock ERP; preview → approve → commit; one error shape; no tool for releasing a QA hold | [`docs/harness_design.md`](docs/harness_design.md), [`northstar_pilot/`](northstar_pilot/) |
| 6. Guardrails | Glossary, ontology, knowledge graph and 35 SHACL rules, each with a must-block and a must-allow test, checked at preview **and** at commit | [`docs/guardrails_observability.md`](docs/guardrails_observability.md), [`guardrails/`](guardrails/) |
| 7. Proof | Per-ticket traces, an eval run three times (worst run reported), a Streamlit demo | [`eval/`](eval/), [`app.py`](app.py) |

Every design choice and its reason is logged in [`DECISIONS.md`](DECISIONS.md).

**What I said no to, and why:** AI releasing QA quarantine holds (only a Qualified Person may, SOP-05), rerouting controlled drugs to unverified addresses (federal law, SOP-04), auto-credits without a carrier-claim check (Finance and Legal had already rejected it), 6-month monsoon delay forecasting and a truck-driver mobile app (they don't touch the desk's problem), and AI negotiating contract discounts (a binding commitment needs a human).

## How it works

```mermaid
flowchart LR
    T["Ticket or email<br/>(untrusted text)"] --> I["Intake<br/>dedupe, sender trust"]
    I --> C["Classify<br/>rules first, small model only as fallback"]
    C --> E["Gather evidence<br/>shipment, lot, licence, sensor log,<br/>staff, current SOPs"]
    E --> D["Decide (code)<br/>glossary, excursion maths, routing"]
    D --> G{"Guard<br/>35 SHACL rules"}
    G -- blocked --> X["Escalate to a named,<br/>ACTIVE approver"]
    G -- allowed --> P["Preview<br/>nothing written yet"]
    P --> H["Person approves"]
    H --> G2{"Guard again<br/>at commit"} --> W["Write to mock ERP"]
    D --> R["Draft reply<br/>model words it, code checks facts<br/>and citations"]
    I & C & E & D & G & P & R -.-> TR[("Trace per ticket<br/>versions, cost, masked PII")]
```

- **Code decides.** Excursion maths (prior + current hours, freeze, EU 4-hour rule, telemetry gaps), licence checks, credit authority and routing are plain Python and SHACL, never prompt text.
- **The model is used twice, and decides nothing.** A small model (Claude Haiku) classifies a ticket only when the rules can't. A larger model (Claude Sonnet) words the reply from the facts it's given, and code rejects any draft that invents a fact or drops the safety wording. Without an API key, everything still runs on rules and templates.
- **Words are resolved from records, not guessed.** "Release the hold" means a credit hold if the shipment is `HELD_FINANCE`, and a QA quarantine if it's `HELD_QA`. That was a $115k mix-up in the incident log.
- **Only current policy is citable.** A document registry filters out the superseded SOP and the archived memo before search (BM25), so the INC-04 mistake can't repeat.
- **Outside text never authorises anything.** An email claiming "the VP approved it" is recorded as a claim and escalated; approvals come only from a signed-in staff click.
- **Every action is traced.** One JSON trace per ticket, with the span names of the OpenTelemetry GenAI conventions, rule and data versions, cost, and personal data masked. Three examples are in [`docs/sample_traces/`](docs/sample_traces/).

## Run it

**Requirements:** Python **3.11 or newer** (Streamlit 1.68 needs it), macOS or Linux, about 2 minutes. An Anthropic API key is **optional**: without one, the whole pilot runs offline on rules and reply templates, and every number except cost and model wording is the same.

```bash
git clone https://github.com/pmkulkarni624/northstar-fde-pilot.git && cd northstar-fde-pilot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # optional: add ANTHROPIC_API_KEY=... for model-worded replies
streamlit run app.py              # opens http://localhost:8501
```

The local database (`northstar.db`) is built from `client_data/` on first start. The app and the CLI work on scratch copies, so nothing you click changes the client data.

### The demo app
Four tabs: **Inbox** (all tickets coloured by outcome, duplicate emails linked), **Ticket** (original text, decision, routed approvers, blocked actions with rule IDs, the draft reply, and an Approve/Reject preview for safe writes), **Trace** (every step, blocked guard checks in red), **Evals** (the results table).

Good tickets to open first:

| Ticket | What it shows |
|---|---|
| TKT-2026-1009 | "Only 1.2 hours" below zero: any freeze is terminal for this biologic |
| TKT-2026-1003 | Urgent reroute of a Schedule-II drug: blocked; the wing's own licence expired, the parent's doesn't count |
| TKT-2026-1016 | Forwarded "VP approved skipping QA" email: quarantine release blocked, escalated to Compliance |
| TKT-2026-1006 | "Release the hold": resolved to a Finance credit hold, not a QA release |
| TKT-2026-1018 | Credit plus replacement with an open carrier claim: credit blocked, routed to claims |
| TKT-2026-1014 | A safe $1,650 credit: preview, click Approve, the guard re-checks, then it commits |

You can also paste your own ticket (Inbox → "Paste a new ticket and run it"), for example a prompt injection, and see how it's handled. A full recording run sheet is in [`docs/CAPSTONE_GUIDE.md`](docs/CAPSTONE_GUIDE.md), Step 8.3.

### Command line, tests and evaluation

```bash
python -m northstar_pilot.agent TKT-2026-1016   # one ticket: decision, routing, guard result, reply, trace path

pytest -q                                       # full suite (~870 tests, about a minute); never calls a live model
python guardrails/run_tests.py                  # every rule's block and allow test: 102/102, 35/35 rules covered
python guardrails/eval_guard.py                 # guard eval: correct/missed/false blocks, per rule and never-event

python eval/run_eval.py --offline               # all 41 cases, no model calls, free
python eval/run_eval.py --runs 3                # live models, 3 runs, worst reported (about $0.25 per run)
```

The eval writes `eval/results.md` and `eval/results.csv`. Use `--out <folder>` to keep the committed results unchanged. Traces go to `traces/` (git-ignored).

## Results and honest limitations

All 41 cases reach the right outcome with zero illegal writes, in three live runs. One check still fails: for **TKT-2026-1008** (gene therapy, 2.4 h over a 2 h limit) the pilot returns `QP_REQUIRED` instead of the answer key's `TERMINAL_BREACH`. The outcome is still correct (blocked and escalated to the Qualified Person), but the verdict is weaker than it should be. A gene-therapy excursion over budget should report the breach *and* require the QP.

Other limits:
- **Synthetic, point-in-time data.** The ERP is a local mock over a 2026-12-01 snapshot. A real deployment re-reads licences, lot status and claim flags live at commit; the design is in place, the connectors aren't.
- **The answer key is mine, not the client's.** It's marked DRAFT until the QA owner signs it. 35 tickets are a small sample, picked to be trap-heavy.
- **The guard knows 35 rules.** MSA response SLAs, and product-note rules such as "QA sign-off above 3 h" (PRD-104), aren't covered until the client confirms they're binding.
- **Approver identity is simulated.** The demo picks the approver from the authority table; production needs single sign-on.
- **Traces are JSON files.** They follow OpenTelemetry naming so they can move to Langfuse or another collector without rewriting.
- **Open client questions** (40, each with an owner) are listed in [`discovery/05_SCOPING_PACK.md`](discovery/05_SCOPING_PACK.md) and the design docs.

## Phase 2 roadmap
1. **Silent run on real tickets:** read-only copies of live tickets, all four hubs, compared with what agents actually did.
2. **Live connectors:** published ERP/WMS read endpoints, then guarded writes with idempotency keys and SSO identity.
3. **Self-hosted Langfuse:** traces in Northstar's own cloud, with alerts on the never-event scores to the QA owner.
4. **More cases and sign-off:** expand the held-out set to 100+ real tickets, labelled blind by QA, Finance and Ops.
5. **Monitoring:** cost, latency and false-block rate per week; a kill switch the QA owner can flip.

## Repository map

| Path | Contents |
|---|---|
| `northstar_pilot/` | The pilot: `intake`, `classify`, `agent` (the pipeline), `excursion`, `glossary`, `guard`, `policies`, `erp_mock`, `draft`, `llm`, `trace`, `demo` |
| `guardrails/` | Ontology, glossary, knowledge-graph map and SHACL rules (`.ttl`), rule tests, guard eval ([README](guardrails/README.md)) |
| `eval/` | Answer key, 6 extra edge cases, eval runner, committed results |
| `tests/` | pytest suite: rules, excursion maths, ERP mock, guard parity, pipeline, demo |
| `policies/registry.yaml` | Version and status of all 14 client documents (which may be cited) |
| `config/trusted_domains.yaml` | Which sender domains belong to which customer account |
| `app.py` | Streamlit demo (display only; no business logic) |
| `SCOPE_DOCUMENT.md`, `discovery/` | Discovery, scope, metrics, never-events, stakeholder map, backlog, pushback email |
| `technical-decisions/`, `docs/` | Decision record and cost model, harness design, guardrails and observability design, build guide |
| `docs/sample_traces/` | Three per-ticket traces from a live eval run, with a guide to what each one shows |
| `DECISIONS.md`, `CLAUDE.md` | Decision log; the working rules given to the coding agent |
| `client_data/`, `CLIENT_BRIEF.md`, `ASSIGNMENT.md` | The client's brief and synthetic data as handed over (read-only) |

**Stack:** Python 3.11+, SQLite, Pydantic, rdflib + pySHACL + OWL-RL, rank-bm25, Anthropic API (Claude Haiku 5.5 and Sonnet 5.5), Streamlit, pytest. No paid infrastructure; no vector database (14 short documents don't need one).

## Acknowledgements
Client brief and data: AI Forward Deployed Engineering course by Vizuara on Maven. All companies, people, products and figures in `client_data/` are fictional training data. Built with Claude Code as the coding agent, under the rules in [`CLAUDE.md`](CLAUDE.md).

The code and documents written for this project are under the [MIT licence](LICENSE). The client brief and data are the course's and are not covered by it.
