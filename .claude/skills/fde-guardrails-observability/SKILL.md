---
name: "fde-guardrails-observability"
description: "Design guardrails and observability for a client AI agent: confused-terms glossary, ontology, starter knowledge graph, rules with block/allow tests, trace spec, masking, incident playbook."
---

# FDE Guardrails and Observability (stop the wrong action, see every action)

This skill picks up where `fde-harness-design` stops. The harness gave the agent tools. This skill makes sure that every action the agent proposes is checked against the client's real rules before it runs, and that every action is recorded so anyone can later answer "what did it do, and why?".

It works for any domain: payments, procurement, claims, HR, field service, customer support. The client's policy is the input; nothing here assumes a particular industry.

Two halves, five layers:
- **Guardrails** (four layers): Dictionary (same words) → Blueprint (new facts) → Map (real facts) → Bouncer (checked actions).
- **Observability** (one layer): Traces (recorded actions).

## Modes
- **Full design**: pilot spec + harness design (or discovery notes) + the client policy → the guardrail and trace sheet, glossary, ontology, starter knowledge graph, rules with tests, trace spec, incident playbook.
- **Starter build**: the design above → small runnable files (Turtle + a test runner) that a coding agent can run, with must-block and must-allow tests passing, plus a guard module wired into the agent's write tools, a guard span on every trace, and a guard eval. Pilot grade: real enough to demo and measure, not the production knowledge graph.
- **Sponsor statement**: one sentence from the client ("just put the rules in the prompt", "we log everything already") → what they are really asking, the layer it belongs to, and a reply of 120 words or fewer.
- **Review**: an existing agent, its prompt, guard code or tracing set-up → red flags by layer, each with its fix.
- **Demo**: walk through the reference example at the end, step by step, for training.

## Inputs
Ask for, or pull from earlier `fde-discovery-*`, `fde-pilot-spec`, `fde-technical-decisions` and `fde-harness-design` output:
- The never-events from the pilot spec (what the agent must never do)
- The policy documents, rulebooks or SOPs the agent must follow, and who owns each
- The agent's write tools: each action it can propose, with its arguments
- Words customers and staff actually use: tickets, e-mails, chat logs, interview notes
- Where each fact lives today (system of record, spreadsheet, a person's head) and how often it changes
- Data rules: what is personal, payment or regulated data; where data may be stored; retention rules
- Who is on call for the agent at the client, if anyone

Don't invent rules, facts, owners or thresholds. An unknown becomes a week-1 task. Every rule cites the policy line it comes from.

## First principles
1. **Accuracy compounds.** A model that applies each rule correctly 97% of the time is right on only about 86% of tickets that touch five rules. Rules that must hold go in code that checks every action, not in the prompt.
2. **Same words first.** No rule can fire correctly on a misread term. Map what people type to one exact term before anything else.
3. **Rules attach to families, not items.** Write a rule once for a group; every member, including future ones, inherits it.
4. **A block must teach.** Every "no" names the rule, the offending value and an allowed alternative, so the agent can fix its own request.
5. **Fail closed.** Anything the rules do not recognise (an invented field, an unknown value) is blocked, not passed.
6. **Guardrails must allow, not only block.** Every rule gets at least one similar request it must let through.
7. **The proof is in the tool call.** Chat text can be wrong and harmless; a tool call changes things. Investigations read tool-call arguments, not replies.
8. **Record versions, or you can't say which change did it.** Prompt, model, tools, rules and data versions go on every trace.
9. **Mask before export.** What never leaves the client's process cannot leak from someone else's server.
10. **The guard sits in the write path.** A check the model can choose to skip is advice, not a guard. Every write tool calls it in code, before the system call, at preview and again at commit.

## Layer 1: Dictionary (glossary)
Question for the client: which words do your people and customers mix up, and which mix-ups cost money?
- Find terms where one word maps to several concepts with different rules (e.g. "refund", "cancel", "return", "dispute", "urgent", "approved"). Sources: tickets, chat logs, interviews, escalations.
- One entry per concept, in SKOS or a table that maps 1:1 to it:

| Field | Meaning |
|---|---|
| prefLabel | the official name |
| altLabel | every string people really type, including codes and abbreviations |
| definition | the meaning, including the rule that matters |
| scopeNote | the known confusion, written down |
| exactMatch | the class or code in the client's system |

- The agent (or a classifier step) resolves free text to a concept before proposing an action. If two concepts match, it asks rather than guesses.

## Layer 2: Blueprint (ontology)
Question: which things share a rule, and what contains what?
- **Classes (families)**: group items that share rules (e.g. a family "final, non-contestable transaction"; "single-use method"; "regulated product"; "manager-approval spend"). Name families after the rule they carry.
- **Relationships**: properties between classes. Mark containment ("is in", "is part of", "reports to") as transitive so the system infers facts nobody typed.
- **Rules about families** stay rules (Layer 4); the blueprint only says who belongs.
- Keep it small: only the classes and properties that some rule or query uses. If no rule needs it, leave it out.
- Write it in OWL/RDFS (Turtle). A family is a class; membership can be stated or inferred.

## Layer 3: Map (knowledge graph)
Question: where do the facts live, and who changes them?
- Facts as subject → predicate → object triples, using only blueprint classes and properties.
- For every fact type record: **source system, owner at the client, how often it changes, how the map is updated** (manual, nightly sync, on change). A stale fact makes a confident bouncer.
- **Starter graph**: hand-write the 20–50 facts the pilot's never-events touch. Production loading from client data is separate work (`fde-knowledge-graph-build`, if it exists); flag it as a week-1+ task with an owner.
- Stamp the map with a version (date or hash). It goes on every trace.

## Layer 4: Bouncer (rules)
Question: what must never happen? Start from the pilot spec's never-events.
- **One rule per never-event** (or per policy line), written in three parts:
  - **When**: which proposed action it applies to (the target class)
  - **Look for**: the pattern that is a violation (a SPARQL query over the action plus the map)
  - **Then say**: the message the agent reads: rule id, what is wrong with which value, the allowed alternative
- **Closed world**: every proposed action must use known fields and known values; anything unrecognised is blocked with a message listing what was not understood.
- **Placement**: the agent proposes an action as structured data → convert it to an action node in RDF → validate against the shapes with the map loaded and inference on → if it conforms, the tool runs; if not, the messages go back to the agent for one retry, then to a person. How this is wired into the tools is in "Harness integration" below.
- **Tests per rule**: at least one request it must block and one close neighbour it must allow. All tests run on every change to rules, map or blueprint.
- **Limits to tell the client** (write them in the spec):
  1. It doesn't keep itself current: a named owner updates the map when policy changes.
  2. It doesn't replace the model: reading tone and finding creative fixes stays with the agent.
  3. It only knows the rules written: coverage is listed, not implied.
  4. It checks actions, not words: a promise in a chat reply needs its own check on the reply.

## Layer 5: Traces (observability)
Question: when something goes wrong, can we answer what happened from the records alone?
- **Standard**: OpenTelemetry spans, so the client can switch tools without rewriting. Use the agreed span names: `invoke_agent <agent>` (one turn), `chat <model>` (one model call), `execute_tool <tool>` (one tool call). The OpenTelemetry AI naming guide may still be marked in development; check current names before quoting them.
- **Record on each span**: model calls: model, tokens in and out, cost, input and output; tool calls: exact arguments and result; **guard checks**: a span or event per check with rule ids, decision (blocked/allowed) and messages.
- **Labels on the first row of every trace**: who (user id), which chat (session id), cost, and the **versions**: prompt, model, tools, rules, map/data.
- **Automatic scores** on traces for each never-event you can detect after the fact (e.g. "wrote without a user yes in the same turn"). Scores are what alerts fire on.
- **Switch-on pattern**: tracing configured once from environment keys; the agent loop wraps turn, model call and tool call. Keys live in the environment or secret store, never in code or a committed file.
- **Tool choice** (state as a recommendation, client decides): data must stay inside → a self-hostable tool (e.g. Langfuse); team already on LangChain/LangGraph → LangSmith; ops team lives in an error monitor → Sentry. Check current licences, hosting options and retention tiers before quoting.
- **Four things to settle with the client before go-live**:
  - **Where**: whose servers hold the traces
  - **What**: what is masked before export (names, account and card numbers, IDs, health data), done in our process; test the masker on real data shapes, because detectors miss and mislabel
  - **Which**: which versions go on every record
  - **Who**: one named person gets the alert, and their first action (usually: roll back one release)
- Also agree **retention** and **who may open traces**: a trace of a work chat is company data, often personal data.

## Incident playbook (reading a trace)
Include it in the deliverables, adapted to the client's tools:
1. Find the turn: filter by user, time and session.
2. Read only the tool calls first: which writes ran, with which arguments.
3. Check the guard spans: was the action checked, which rules ran, what was decided.
4. Compare versions on the trace with the last good one: prompt, model, tools, rules, data. One filter usually names the change.
5. Check the turn boundaries: did a required human step (a yes, an approval) happen between preview and write?
6. Write the fix where the rule belongs (tool, bouncer, map), add a must-block test that reproduces the incident, and add a trace score so it alerts next time.

## Starter build (when asked)
Produce files a coding agent can run with `rdflib` and `pyshacl` (Python). Keep each file small and commented in plain words.
- `glossary.ttl`: SKOS entries
- `ontology.ttl`: classes, properties, transitive containment
- `map.ttl`: the starter facts, with a version triple
- `shapes.ttl`: one SHACL shape per rule (target class, SPARQL select, message with rule id), plus closed shapes on action classes
- `tests.yaml`: per rule, the must-block and must-allow proposed actions, each with the expected rule ids
- `run_tests.py`: loads the graphs, turns each test action into RDF, calls `pyshacl.validate(data, shacl_graph=shapes, ont_graph=ontology, inference="owlrl", advanced=True)`, and prints a pass/fail table with the messages
- `README.md`: how to run it, what each file is, who owns which file at the client
- `guard.py`, `eval_guard.py`: see Harness integration below
Run the tests and report the table. A rule is not done until both its block and allow tests pass.

## Harness integration (the guard in the write path)
The guard is not done when its tests pass. It is done when no write tool can run without it. Builds on the tool contract and error contract from `fde-harness-design`.
- **One entry point**: `validate_action(action) -> Decision`.
  - Input: tool name, arguments, and context (who asked, on whose behalf, ticket or session id, origin: person, schedule or outside event).
  - Steps: resolve free-text values through the glossary → build the action node → validate against shapes with the map loaded (cached at start-up) and inference on.
  - Output: `allowed`, `rule_ids`, `messages`, `unknown_fields`, `requires_approval_by` (a role, or none), `map_version`, `rules_version`, `latency_ms`.
- **Called inside every write tool, in code.** Never a separate "check" tool the model may skip. Flow per write tool:
  1. Validate the input schema at the door.
  2. `validate_action` on the preview. Blocked → return the error contract (`ok=false`, `error` = the messages, `next_step` = the allowed alternative or the escalation). Allowed → return the preview.
  3. On confirm, **validate again** before the system call: facts can change between preview and commit (a hold placed, a licence expired, an approver gone off shift).
  4. Only then call the client's system.
- **Retry budget**: one corrected retry after a block. A second block on the same request goes to a person with the messages attached. No loops.
- **Escalation is a query, not a prompt.** Who may approve what (role, limit, region, availability or on-duty status) lives in the map. "Escalate to someone active with authority for this amount, product and region" is a SPARQL query whose answer goes in the decision. Nobody unavailable, or no one with authority → a named fallback role, never "any manager".
- **Fail closed on guard failure**: if the guard errors, times out or cannot load the map, the write does not run and the failure is traced and alerted. A guard outage must not become an unguarded window.
- **Reads**: guard only writes by default. Add read checks where a read can expose regulated or another customer's data.
- **Outside text**: values that came from e-mails, documents or web pages are marked by origin in the context. Rules can then block actions whose key values (addresses, amounts, approvers) came only from outside text.
- **Trace**: wrap each call in a `guard <tool>` span (a custom name, not part of the OpenTelemetry AI guide), a child of the `execute_tool` span. Attributes: decision, rule ids, messages, unknown fields, approver role, map and rules versions, latency. Blocked attempts stay on the trace even when the retry succeeds: they are the audit evidence that the guard worked.
- **Eval hook** (`eval_guard.py`, or a mode in the client's eval harness): replay labelled cases (whole tickets, or proposed actions) and compare to the expected decision and rule ids. Report four counts separately:
  - correct blocks
  - correct allows
  - **missed blocks** (a never-event leaked): the gate is zero on never-event cases
  - **false blocks** (a good action stopped): agree an acceptable rate with the client, because over-blocking is how pilots lose users
  Never report one blended accuracy figure for the guard.
- **Speed**: measure typical and slowest guard latency on the client's machines and record it on the span. Load and cache graphs at start-up; don't re-parse per call.
- **Change control**: glossary, ontology, map and shapes are versioned files with named owners. Every change runs the rule tests and the guard eval before release, and the new versions appear on every trace from that release on.

## Sponsor statements and what they become
| They say | Layer | What it becomes |
|---|---|---|
| "Just put the rules in the prompt." | Bouncer | Rules checked in code on every action; the prompt explains, the bouncer enforces |
| "The model is 97% accurate." | Bouncer | Per-rule accuracy compounded over the rules a request touches, and the daily count of wrong actions at their volume |
| "Our people know what customers mean." | Dictionary | A written glossary of the mix-ups, with the words actually typed |
| "The rules are in the policy PDF." | Blueprint + Map | Families and facts with an owner and update path; the PDF is a source, not a store |
| "We already log everything." | Traces | Per-turn traces with tool arguments, guard decisions and versions; logs don't tell one turn's story |
| "Send everything to the vendor's dashboard." | Traces | Masking in our process before export; where, what, which, who agreed in writing |

## Deliverables
One document:
1. **Guardrail and trace sheet**: one row per layer. Layer · question for the client · what we wrote down · source of truth · owner at the client (named role) · how it is tested.
2. **Glossary**: the confused terms, table or SKOS.
3. **Ontology**: families and relationships, with the rule each family exists for.
4. **Map plan**: fact types with source, owner, change frequency, update path, version stamp. Starter facts if in scope.
5. **Rule book**: per rule: id, never-event or policy line, when / look for / then say, must-block and must-allow tests. Closed-world rule. The four limits.
5a. **Integration plan**: which write tools call the guard, at preview and commit; retry budget; escalation query and fallback role; fail-closed behaviour; guard span attributes; guard eval gates (missed blocks, false-block rate).
6. **Trace spec**: span names and attributes, labels, versions, guard spans, scores, masking list, retention, access, where stored, alert owner and first action, tool recommendation.
7. **Incident playbook** for the client's tools.
8. **Sponsor reply** (120 words or fewer) if a sponsor statement is in play.
9. **Open questions / week-1 tasks**: every unknown, with an owner.
In starter-build mode, add the files, the rule test table and the guard eval table (four counts). In sponsor mode, return the layer, what they are really asking, and item 8. In review mode, return red flags by layer, each with its fix and the sheet row it changes.

## Red flags
- A never-event enforced only by a line in the prompt
- Rules written per item instead of per family; a new item that silently escapes every rule
- A block message that says "denied" without the rule, the value or an alternative
- Unknown fields or values passing because no rule matched (fails open)
- A guard the model calls as a tool, so it can skip it; or a write tool that can run without the guard
- Validated at preview, not re-validated at commit
- A guard error or timeout that lets the write through
- Escalation written as "notify a manager" in the prompt instead of a query over authority and availability
- Guard eval reported as one accuracy number, with missed blocks and false blocks not separated
- Rules with block tests but no allow tests
- A map with no owner, no update path or no version
- Guard checks that leave no record on the trace
- Traces without tool-call arguments, or without prompt, model, rules and data versions
- Masking done in the vendor's dashboard instead of before export
- Keys in code or a committed file
- No named alert owner, or an alert with no agreed first action
- "We'll add observability after the pilot"

## Caveats
- Figures in the reference example and the course it came from (accuracy, latency, cost) are illustrations. Measure on the client's system before quoting numbers.
- Tool features, licences, prices and the OpenTelemetry AI naming guide change. Check current docs before putting them in a client document.
- SHACL and OWL are one way to build the bouncer. If the client's stack can't run them, keep the same four layers and the same tests in their rules engine or code; the method matters more than the format.

## Reference example: Salesforce–SAP order connector (continued, illustrative)
After `fde-harness-design`: reps create SAP sales orders from closed-won deals through `create_sales_order` (preview, then confirm), acting as the rep.
| Layer | What we wrote down | Owner | Test |
|---|---|---|---|
| Dictionary | "rush", "expedite" and "priority" mean three things: a delivery priority code, a paid express freight option, and a credit-hold override request (never the agent's to grant) | Order desk lead | "Rush this, credit's fine" resolves to delivery priority, never to the override |
| Blueprint | Families: export-controlled material, consignment plant, credit-blocked customer; plant "is in" sales org, transitive | Order desk lead + FDE | A new plant in an existing sales org inherits that org's rules |
| Map | Material → export class (SAP master data, weekly sync); customer → credit status (looked up live, never stored); version = sync date | SAP master-data team | Map version on every trace matches the last sync |
| Bouncer | R1: no order for export-controlled material to a country without a licence on file. R2: no order to a credit-blocked customer; message routes to credit team. R3: unknown order type or field → block | Compliance; credit manager | R1 blocks a licence-less export, allows the same material domestically; R3 blocks an invented "rush_override" field |
| Traces | invoke_agent / chat / execute_tool spans; guard span per proposal; labels: rep id, opportunity id as session, prompt, model, tool, rules, map versions; score "order_confirmed_without_preview"; mask customer contact data; traces stay in client-hosted Langfuse, 90 days | IT security; alert to order desk lead, first action: switch confirm to manual | A replayed confirm without preview scores 1 and alerts |
Lesson: the sheet turns "the agent knows our rules" into five owned layers, each with a test the client can run.