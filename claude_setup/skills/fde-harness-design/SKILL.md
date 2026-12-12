---
name: "fde-harness-design"
description: "Design the agent harness (tools, memory, workflows, background agents, triggers) for a client AI pilot: harness sheet with owners and never-events, layer specs, guards, tests, readiness criteria."
---

# FDE Harness Design (the five layers)

This skill picks up where `fde-technical-decisions` stops. Decision 5 said how much freedom the AI gets. This skill builds that decision as code around the model, in five layers, and writes down who at the client owns each one and which never-event it protects.

The harness is everything around the model: system prompt, tools, the loop that runs tool calls, memory, schedules, event listeners, guards, limits and logs. The model only reads text and writes text. Everything else is our code.

Use it in three modes:
- **Full design**: pilot spec + technical decision record (or discovery findings) → harness sheet, layer specs, guards and rollout, readiness criteria, acceptance tests.
- **Sponsor statement**: one sentence from the client ("just connect it to the API", "make it remember everything") → the layer it belongs to, what they are really asking, the four decisions, and a reply of 120 words or fewer.
- **Harness review**: an existing agent design, architecture diagram or repo → red flags by layer and the fix for each.

## Inputs
Ask for, or pull from earlier `fde-discovery-*`, `fde-pilot-spec` and `fde-technical-decisions` output:
- The pilot spec: users, workflow, never-events, autonomy decision
- The client's systems: APIs actually published (not "it has an API"), what the screens do that the API skips, identity and permission model, event or webhook support
- Who does the work today, on what schedule, and what they repeat every day
- Which inputs come from outside the company (e-mail, web, supplier portals, chat channels anyone can post in)
- The harness the client already pays for (Claude, Copilot, other), if any

Don't invent rules, owners or volumes. An unknown becomes a week-1 task.

## First principles
1. **A prompt is a request; a tool is a wall.** A rule that must hold goes in code. In a borrowed harness, only your tools come along: your prompt stays behind.
2. **The window is all it reads.** Memory is text the harness chooses to put back in. Every call re-sends everything, including every tool definition.
3. **When the steps are known, write them down.** Keep the model for judgement: understanding the request and filling values.
4. **Nobody watches a run a clock or an event starts.** Design what it leaves for a person, and who reads it.
5. **Who started a run limits what it may do.** Outside text is data, never instructions.

## The five layers
For each layer: the question to answer with the client, three decisions, what lands in the spec, and the never-event.

### 1. Tools: what may it do, and as whom?
- **One tool per business job**, named after work people do (check stock, add bank account), not one per endpoint and never one "call any API" tool. Count them; a short list beats hundreds of buttons.
- **Rules inside the tool**: limits, preview before every write (commit only on an explicit confirm), nobody approves their own request, input schema at the door, capped results, no secrets in results.
- **It acts as the signed-in user**, with their permissions and limits. Never a service account that can approve anything.
- **Tool contract**: name, description and input schema are what the model sees. Also record read/write, services called, timeout and retries, output schema, an example. Every failure returns the same error contract: `ok=false`, `error` in words, `next_step`, and the system's own code.
- **Borrow or build**: if the client already pays for Claude or Copilot, serve the tools over MCP and borrow that harness for chat. Build your own harness when rules must hold with nobody watching (background runs, triggers).
- **Discovery check**: what do the screens do quietly that the API skips (auto-filled fields, hidden buttons until verified)? Each one becomes a rule in a tool.

### 2. Memory: what does it know tomorrow morning?
- **Preferences, not facts.** How the user likes to work goes in memory. Anything with a system of record (stock, prices, terms, status) is looked up every time.
- **Who may write**: only the user's own messages, or a nightly tidy job. Text from e-mails, documents and web pages never writes memory. Record the source of every line.
- **How it forgets**: dates on facts, expiry for temporary arrangements, and a plain page the user can open, edit and clear. Stale memory answers wrongly with confidence.
- Size: a small profile with a cap, always loaded. Add search only when the archive outgrows the profile.

### 3. Workflows: which jobs go the same way every time?
- **Workflow or agent**: if the steps and their order are known, write a workflow and call the model only inside steps that need judgement. An agent is far more calls and cost, and takes a different path each run.
- **Spine plus conditions**: a short fixed spine every case needs; every other step runs only when its condition holds. A process document is not a workflow: it was written for a person who knows when each step applies. Find the conditions in discovery (validation rules, cases that quietly stay in Draft).
- **Done = target status reached**, not "all steps ran". Repeat until the status stops changing.
- **Parameters the client owns** (tolerances, thresholds, channels): one number each in the workflow file, set by the business owner, not the FDE.
- **Approvals are steps**: the run pauses, saves state, costs nothing while waiting, and resumes without repeating a step.
- **Handover**: the workflow as a file plus a builder or form, not a diagram.

### 4. Background agents: what runs when nobody asks?
- **Drafts first, sends later.** Nothing leaves the company without a click until the pilot has earned it.
- **Design the pile**: everything it can't finish lands in front of a named person, with the reason, read on a schedule. A pile nobody reads is a failed pilot.
- **Five guards, each with an owner**: run log, drafts not sends, approvals, a budget (per run and per period), a kill switch (one for all, one per agent).
- Plan for the four quiet failures: it runs twice (idempotency), something is down (back off and retry, spend nothing while down), it loops (step and cost ceilings), it does something irreversible (drafts, approvals).
- **Rollout**: shadow first, for the length the pilot spec's silent-run phase sets. That length was sized from volume, process cycle and the sponsor's date, and the sponsor signed it: never substitute a default. It does the work, a person still does it, you compare. Then go live at the spec's dated gate. If a background agent needs a longer shadow than the spec allows (for example, a weekly job needs several cycles to compare), raise it as a change to the spec for the sponsor to re-sign, not a quiet override.

### 5. Triggers: what starts it, and do we trust it?
- **Push or poll**: push if the client's system can call you; otherwise poll on a timer and write the delay into the spec.
- **Duplicates are normal**: give every event a key (e.g. message ID, or supplier + invoice number + amount), skip what you've seen, keep an event log so you can replay safely after an outage.
- **Origin on every run**: started by a person, a schedule, or an outside event. Outside events may read and draft, never decide.
- **The rule**: never combine outside text, private data and a way to send in one run. Typical fix: the first step only sorts the input and has no tools; outbound messages are drafts a person sends.

## Sponsor statements and what they become
| They say | Layer | What it becomes in the spec |
|---|---|---|
| "The system has an API. Just connect the agent." | Tools | A short list of jobs, each with its rules inside |
| "Make it remember every customer." | Memory | Memory for preferences; the system of record for facts |
| "The process is documented. Give it the documents." | Workflows | A workflow with a spine and conditions found in discovery |
| "Lights-out. No people." | Background | Fewer people, each one named, and a pile they read |
| "Read the inbox and deal with whatever arrives." | Triggers | A workflow the sender can't steer; drafts only |

## Production readiness
Propose thresholds; the client agrees and signs them. Measure before and after hardening, and put the table in the spec's proof block.
- Schema: every tool has input and output schemas; 0 violations in regression
- Reliability: non-business errors at or below an agreed rate; 100% of failures in the error contract
- Model usability: pass rate per host the client will use, measured, not assumed
- Latency: typical and tail, per tool
- Payload: every list tool paginates; nothing above the agreed size
- Idempotency: 0 duplicate postings under retries and replays
- Timeouts: declared and tested on every tool
- Regression: coverage of all write tools
- Host compliance: each tool behaves correctly on every host in scope
- Change management: versioned, published, release notes, client sign-off

## Deliverables
One document:
1. **Harness sheet**: five rows. Layer · what we chose · who owns it at the client (a named role) · the never-event it protects · how it is enforced (code, a missing tool, or a person; never "the prompt") · the test that proves it.
2. **Layer specs**: tool list (name, read/write, rule inside, acts as whom); memory plan (what's stored, writers, forgetting, where the user edits it); workflow files (trigger, parameters with owner, spine, conditional steps, approvals, done-status); background agents (schedule, reads, may change, leaves for whom); triggers (event, match, action, trust level, dedupe key).
3. **Guards and rollout**: the five guards with owners; shadow period and go-live gate taken from the pilot spec's rollout gates (cite the gate), or a proposed change to them for re-sign-off; go-live criteria.
4. **Readiness criteria** table with proposed thresholds.
5. **Acceptance tests**: one per never-event, plus a duplicate event, an outage mid-run, and an injected instruction in outside text.
6. **Sponsor reply** (120 words or fewer) to their current statement.
7. **Open questions / week-1 tasks**.
In sponsor-statement mode, return the layer, the four decisions and item 6. In review mode, return red flags grouped by layer, each with its fix and the harness-sheet row it changes.

## Red flags
- A never-event enforced only by the prompt
- An agent given raw API or database access, or a single "call any API" tool
- A tool running as a service account instead of the user
- Customer facts, prices or stock kept in memory
- Outside text able to write memory, or memory with no source per line
- An agent where the steps can be written down; a process document used as the workflow
- A business parameter (tolerance, threshold) set by the FDE or the model
- A background run that sends instead of drafts, or a pile with no named reader
- No dedupe key, no event log, no kill switch, no budget
- Outside text, private data and a send channel in the same run
- Go-live without a shadow period

## Caveats
- Benchmarks from training material (token counts, costs, pass rates) are illustrations. Measure on the client's own system before quoting numbers.
- Host features (connector approval prompts, MCP support, plan restrictions) change. Check the current docs for the hosts in scope.

## Reference example: Salesforce–SAP order connector (continued, illustrative)
After `fde-technical-decisions`: five SAP tools over published APIs, a read-only agent for questions, a sales-order workflow with order-desk approval. The harness sheet:
| Layer | What we chose | Client owner | Never-event | Enforced by |
|---|---|---|---|---|
| Tools | 4 read tools + create_sales_order (preview, then confirm), signed in as the rep; no price or credit-hold tool | SAP integration team | A price change or credit-hold release | Missing tool |
| Memory | A page per rep (territory, default plant, ship-to habits); stock and credit always looked up | Each rep | A customer e-mail's text saved as the rep's preference | Code: only the rep's messages write |
| Workflows | Closed-won deal → sales order: fixed spine, conditional export and split-delivery steps; done = order approved | Order desk lead | A step skipped or an order created twice | Code: status check, dedupe on opportunity ID |
| Background | Nightly: drafts reminders for expiring quotes; failed order previews go to a morning pile | Named order-desk clerk | Anything sent to a customer without a click | Drafts only |
| Triggers | Salesforce pushes "Closed Won"; customer e-mail is not a trigger in the pilot | VP Sales (sponsor) | An e-mail deciding what a run does | Design: no e-mail trigger |
Lesson: the harness sheet turns "it's an agent" into five owned choices the client can check.