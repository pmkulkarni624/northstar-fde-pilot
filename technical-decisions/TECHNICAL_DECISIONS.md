# Technical Decisions — Northstar BioLogistics Phase-1 Pilot

| | |
|---|---|
| **Client** | Northstar BioLogistics |
| **Sponsor** | Meera Krishnan, VP Operations |
| **Owner of correctness** | Dr. Marcus Vance, Head of QA |
| **Author** | Abi, Forward Deployed Engineer |
| **Date** | 2026-12-12 (prices checked this day) · inputs: `SCOPE_DOCUMENT.md`, `client_data/structured_exports/legacy_erp_api_spec.json` |
| **Mode** | Full pass: six decisions, re-scoped spec, cost and speed estimate, boardroom reply, week-1 tasks |

Tags: **[M]** measured · **[E: name]** estimate · **[?]** unknown → week-1 task (Q-numbers continue the register in `discovery/05_SCOPING_PACK.md`; new ones start at Q24).

**The shape in one line:** the model reads, code decides, a person approves. One model call per ticket; no agent loop; no generated policy answers; no production writes.

---

## Facts this rests on

| Fact | Value | Tag |
|---|---|---|
| Volume | 400+ tickets/day across 4 hubs; ≈12,000/month at 400/day | [E: Meera] |
| Ticket size (sample) | Mean 200 characters / 32 words; emails ≈700 bytes | [M] 35 tickets, 5 .eml |
| Real ticket size | Threads, signatures and attachments not in the sample | [?] Q27 |
| Policy library | 14 files, 2,438 words; 12 current files, 16,579 characters (≈2,250 words, ≈5,600 tokens) | [M] |
| Cost of a mistake | Money moves (credits), controlled drugs move (reroutes), patients receive unsafe product (clearances); 12 incidents, $1.42M | [M] |
| ERP API | 3 READ + 5 WRITE endpoints; "minimal business-rule validation; callers are responsible" | [M] API spec note |
| Written data/security policy | Not supplied | [?] Q6, Q25 |
| Latency users tolerate | Not asked yet; spec bar K5 ≤30 s per decision pack | [?] Q26 |
| Cost ceiling | $0.50 per ticket (spec target K6: mean ≤$0.05) | [E: Meera] |
| Repo rules | Business rules only in `guard.py` and `excursion.py`; writes preview unless `confirm=True`; ticket text untrusted; tool arguments from lookups | [M] `CLAUDE.md` |

---

## 1. Technical decision record (six rows)

| # | Decision | Chosen | Turned down | Why | What would change our mind |
|---|---|---|---|---|---|
| **D1** | **Where AI sits** | **Option B:** one model step (read the ticket → fixed JSON of intents, IDs, claims) inside fixed code steps. Code fetches records, resolves terms, runs every rule. A person approves every write and every "usable" statement | **A:** no model (regex IDs + agent picks intent from a dropdown). Kept as the comparison baseline and the privacy fallback. **C:** model runs the conversation and writes replies | Every incident was a skipped check on a written rule, so the rules are code. Language is messy at only one point: free prose, several intents per ticket (TKT-1018, 1020), and claims to verify, not trust ("Meera approved", "no subrogation needed"). Models are weak at sums, dates and units, and excursion maths is exactly that | Option A matches B's agent minutes in the silent run → drop the model entirely. Real tickets prove far longer or messier than the sample → keep B, raise the model bar |
| **D2** | **Knowledge** | **Registry of current documents, cited by code.** Each rule in `guard.py`/`excursion.py` carries its SOP section ID, so the citation is deterministic. A section-level keyword index (BM25) over **CURRENT** documents only, for the rare open policy question; the reply quotes the section and an agent sends it. The terminology memo becomes the glossary (code) | **Whole corpus in prompt** with free-text answers. **Embeddings / vector RAG.** **Fine-tuning** "so it knows our SOPs". **LLM wiki** | The library is small (12 current files, ≈5,600 tokens) and changes rarely. The risk is staleness (INC-04) and free-text advice, not finding things. The rule that fires already knows its source. Fine-tuning teaches behaviour, not facts, and would freeze superseded rules into weights. Experts don't disagree here; the documents do (F6, F7), so it needs an owner's ruling, not a wiki | Library grows past ~100 documents, or open policy questions exceed ~10% of volume → add vector retrieval with status filters. Two experts answer the same question differently → write a signed wiki page |
| **D3** | **Model** | **A bar, not a model.** Intake bar on the 40 gold cases + 12 replays, each run 3 times: intents correct ≥97%; zero missed intent on multi-intent tickets; 100% of authority/override claims flagged; schema-valid JSON ≥99.5%. Run a **small (Claude Haiku 5.5)** and a **large (Claude Sonnet 5.5)** model; take the cheapest that clears it. Model name lives in one config line | Choosing a model up front; "the newest/largest model" by default | On short, structured extraction, cost differs ~20× between sizes (§3) while the decision-making sits in code. So model accuracy only has to be good at reading. Non-determinism is handled by 3 runs per case and schema validation on every answer | Small model misses cluster on one pattern that a format fix can't solve → large model, or small first with large on schema failure. A new model appears → rerun the same test, one-line switch |
| **D4** | **Hosting** | **Build week (G1): vendor API** on the synthetic sample (the handover says all data is synthetic). **Real tickets (G2–G3): the cheapest place the written policy accepts.** If Northstar already has AWS or Google Cloud approved, use Claude through Bedrock or Vertex AI **regional endpoints** (EU tickets processed in the EU); otherwise the vendor API under a no-training, agreed-retention contract | Rented GPUs with open weights; own hardware | The real fears are patient details in ticket text and EU personal data (GDPR), which are about where data goes and who sees it. That's answered by contract and region, not by owning a GPU. Self-hosting breaks even at ~2,600 tickets/day even at large-model prices (6.5× today's volume), before an engineer, a spare GPU and re-testing at every upgrade (§3) | The written policy forbids third-party and client-cloud processing → rented GPUs in Northstar's account. No clearance by 12-07 → silent run uses Option A (no ticket text leaves Northstar) |
| **D5** | **Autonomy** | **Workflow, not agent.** Code chooses every next step. The model makes one call and has **no tools**. Code calls 3 read tools and 4 sandbox write tools (§2); writes default to preview (`confirm=False`) and commit only on a named human's approval. `release_quarantine_lot` is **not registered** | An agent loop choosing its own lookups and actions | The steps can be written down (they're in the SOPs). Mistakes are expensive and hard to undo: a dispatched controlled drug, a posted credit. An agent costs ~11× a single call on the large model ($0.073 vs $0.0067), breaks the K6 mean bar, and varies its path run to run | Phase 2 read-only investigations where steps can't be fixed in advance (e.g., "why is this order late?"), mistakes are cheap, and every write still goes through this workflow |
| **D6** | **Proof** | **Three numbers agreed before building.** How right: K1 0 never-events, K2 ≥95% correct (misses are over-escalations), K3 100% current citations, K4 0 invented facts. How fast: K5 P95 ≤30 s per pack (to be confirmed with agents, Q26). How much: K6 mean ≤$0.05, max ≤$0.50. Checks in order: **code checks on every answer** → human review (Marcus Vance reads 25 packs a week). No model-as-judge in Phase 1: replies are templates, so there's no free language to grade. Answer key `eval/answer_key.yaml` signed by Marcus Vance before build | A demo on hand-picked tickets; "accuracy" with no speed or cost | Fluent isn't true, and one run proves nothing. Code checks catch every writable rule on every answer; the human sample catches what code can't see. Comparing against Option A shows the model earns its place | Free-text replies return in Phase 2 → add a model-as-judge, validated against Marcus Vance's ratings first |

---

## 2. Re-scoped pilot spec (changes marked with decision number)

Problem, users, success metric, gates and dates are **unchanged** from `SCOPE_DOCUMENT.md`. Only the lines below move.

### What we build (D1, D2, D3, D5)
| ID | Part | Model / code / person | Change |
|---|---|---|---|
| B1 | Ticket reader | **Model**, one call, no tools; output validated against a fixed JSON schema (intents from a closed list, IDs, requested actions, claims). Invalid output → one retry → else Option A form for the agent. Model chosen at G1 by test (Haiku 5.5 vs Sonnet 5.5) | **[D1][D3][D5]** was "LLM (small model)" |
| B1a | ID extraction | **Code** (regex for SHP-/LOT-/ACC-/PRD-/TKT-), run before the model; model IDs must match regex IDs | **[D1]** new |
| B2 | Record lookups | **Code** calling `lookup_shipment`, `lookup_account` (+ parent), `lookup_inventory_lot`; sensor logs and staff authority read from exports (no API endpoint exists) | **[D5]** tools named; API gap → Q24 |
| B3 | Term resolver | **Code**: glossary from MEMO-2026-10, resolved against record state (e.g., `HELD_FINANCE` ⇒ credit hold) | unchanged |
| B4/B5 | Rule gate, excursion calculator | **Code** in `guard.py` / `excursion.py` only; each rule returns its SOP section ID | **[D2]** citation now comes from the rule |
| B6 | Policy knowledge | **Code + retrieval**: registry of 12 CURRENT documents (status, version, effective date from headers); section-level BM25 for open questions; reply quotes the section verbatim. No embeddings, no generated policy answers | **[D2]** was "current-only retrieval with citations" |
| B7 | Approval preview + router | **Code → person**: write tools called with `confirm=False`; commit only with `confirm=True` after the named, ACTIVE approver accepts | **[D5]** |
| B8 | Replies | **Code templates** filled with record values → **person** sends | unchanged |
| B9 | Trace | **Code**: logs model input/output, every lookup, rule result, citation, approval | unchanged |

**Tools the code may call (D5), mapped to `legacy_erp_api_spec.json` v2.3:**

| Endpoint | Type | In the harness | Guard |
|---|---|---|---|
| `lookup_shipment` | READ | Yes | — |
| `lookup_account` | READ | Yes, plus a second call for `parent_account_id` (commercial benefits only) | Licence never taken from parent (NE-3) |
| `lookup_inventory_lot` | READ | Yes, split into two typed functions (`by_lot_id`, `by_product_and_hub`): the spec's `lot_id_or_product_id` mixes two kinds of ID | — |
| `issue_credit_memo` | WRITE | Sandbox; preview by default | Amount ≤ approver limit, summed per shipment (anti-split); `subrogation_open=false` and no pending claim; lot ≠ RECALL; no free replacement on the same shipment. `approver_staff_id` must equal the authenticated human who approved, ACTIVE, with authority. The API checks none of this |
| `create_reshipment` | WRITE | Sandbox; preview by default | Lot RELEASED, qty, expiry ≥30 days; `ship_to_address` taken from `verified_ship_to_address`, **never ticket text**; controlled/ATMP licence; gene therapy never; >$5k → Ops Lead |
| `reroute_shipment` | WRITE | Sandbox; non-controlled only | Controlled/ATMP → blocked unless the address equals a licence-verified address; `requested_by` = authenticated agent ID, never ticket text |
| `escalate_ticket` | WRITE | Yes (queue write is low risk) | Named ACTIVE person in summary; `evidence_refs` from trace |
| `release_quarantine_lot` | WRITE | **Not registered** | NE-2 is enforced by the tool's absence |

**API gaps found (D5) → Q24:** no sensor-log or staff lookup endpoint; no idempotency key on writes (a retried call could post a second credit; the harness keeps a per-shipment ledger); approver IDs are free parameters the server trusts; `escalate_ticket` queues are QA / Finance / Compliance / Ops Lead only, with no Security queue for phishing and no Carrier Claims queue for STF-117.

### Not in this pilot (D1, D2, D4, D5) — with the trigger that brings each back
| Deferred | Trigger |
|---|---|
| Vector / embeddings retrieval **[D2]** | Library >~100 documents, or open policy questions >10% of tickets |
| Fine-tuning **[D2]** | Never for facts. For format only, if the small model fails the schema bar at volume |
| Agent loop for investigations **[D5]** | Phase 2, read-only, after the workflow passes G4 |
| Production write-back (B10) **[D5]** | IT/ERP owner named, server-side checks or a guarded gateway, idempotency keys (Q24) |
| Self-hosted model **[D4]** | Written rule forbids API and client cloud, or volume >~2,600 tickets/day at large-model prices |
| Model-as-judge **[D6]** | Free-text replies introduced |

### Never-events and their enforcers (D1, D2, D5, D6) — none rely on the prompt
| # | Enforcer |
|---|---|
| NE-1 Non-released lot | Code (`guard.py`) before `create_reshipment` / reroute / stock answers |
| NE-2 Quarantine release | **Missing tool** |
| NE-3 Licence/address | Code; address argument bound to the lookup value |
| NE-4 Unsafe "usable" | Code (`excursion.py`) + **person** (QP approves every disposition) |
| NE-5 Credit blocks | Code (limits, ledger, subrogation, recall, double-dip) + **person** (approver) |
| NE-6 Emailed authority | Code: authority comes only from the staff table and the authenticated approver; text claims are logged as claims |
| NE-7 Unresolved term | Code (glossary resolved against record state; unresolved → escalate) |
| NE-8 Stale document | Code (registry status filter; superseded/archived never indexed) |
| NE-9 Wrong routing | Code (`availability_status = ACTIVE` and authority flags at run time) |
| NE-10 False "done" | Code (reply status taken from the tool result) |

### Data and access (D2, D4, D5)
| Item | Where it runs / signed in as | Owner | Change rate | Visibility |
|---|---|---|---|---|
| Synthetic sample, exports (G1) | Vendor API for B1; everything else local | Vikram Nair | Snapshot | Pilot team |
| Real ticket copies (G2–G3) | Location per written policy: client-cloud regional endpoint or vendor API under contract (Q6, Q25); fallback Option A, no text leaves Northstar | Data-privacy officer | Live | Pilot team, QA reviewers |
| Policy registry | Local, built from document headers | Compliance / Marcus Vance | Rare; rebuild on any new version | All agents |
| ERP/WMS | Mock sandbox only; writes signed with the approving human's staff ID | IT/ERP owner (unnamed, Q2) | — | — |

### How we'll know (D3, D6)
- Silent run compares **Option B (model)** with **Option A (regex + dropdown)** on the same tickets: agent minutes, K2, cost.
- Three numbers, unchanged thresholds: K1–K4 (right), K5 (fast), K6 (cost).
- Every case run 3 times; the result is the worst of three for never-events.

### People we need (D2, D4, D6)
Added: **IT/ERP API owner** (API gaps, Q24) · **cloud/security reviewer** (hosting, Q25) · **answer-key owner** Marcus Vance (signs `eval/answer_key.yaml` by 12-07) · **model-config owner** after the pilot (part of Q21).

### Time-box (D3, D4, D6)
- **G1 (by 12-07):** model choice. Haiku 5.5 vs Sonnet 5.5 on the gold set, 3 runs each; cheapest passing model is fixed in config.
- **12-07:** privacy go/no-go for real ticket text. No-go → silent run proceeds with Option A, so the G2 date holds; the model is re-introduced once clearance lands.
- A client-cloud security review can take weeks. If one is needed and not already approved, it can't block G2; Option A covers the gap.

---

## 3. Cost and speed estimate

### Prices (checked 2026-12-12)
Source: Anthropic, *Claude API pricing*, platform.claude.com/docs/en/about-claude/pricing, read 2026-12-12; USD per million tokens, standard tier.

| Model | Input | Cache hit | Output | Batch (in/out) |
|---|---|---|---|---|
| **Small:** Claude Haiku 5.5 (prompts ≤100k tokens) | $0.10 | $0.01 | $0.50 | $0.05 / $0.25 |
| **Large:** Claude Sonnet 5.5 | $2.00 | $0.10 | $10.00 | $1.00 / $5.00 |

GPU: NVIDIA L4, median on-demand **$0.80/GPU-hour** across 19 providers (getdeploying.com, as of 2026-12-10).

### Token budget per ticket (B1, one call)
| Part | Tokens | Basis |
|---|---|---|
| Fixed prompt: instructions, JSON schema, closed intent list, 6 short examples | 1,500 | [E: Abi] design size |
| Ticket text | 600 | [E: Abi] design value. The sample averages ≈80 tokens and emails ≈230 [M], so 600 allows for real threads and signatures (Q27) |
| Output JSON | 250 | [E: Abi] intents + IDs + claims |
| Retry allowance | ×1.1 | One retry on schema failure, assumed ≤10% |

### Cost per ticket = (input tokens × input price + output tokens × output price) ÷ 1,000,000
| | Small (Haiku 5.5) | Large (Sonnet 5.5) |
|---|---|---|
| Uncached: 2,100 in, 250 out | 2,100×0.10 + 250×0.50 = **$0.000335** | 2,100×2.00 + 250×10.00 = **$0.006700** |
| Fixed prompt cached ¹ | 1,500×0.01 + 600×0.10 + 250×0.50 = $0.000200 | 1,500×0.10 + 600×2.00 + 250×10.00 = $0.003850 |
| **Uncached + retry allowance (design figure)** | **$0.00037** | **$0.0074** |
| Per month at 12,000 tickets | **$4.42** | **$88.44** |
| vs K6 bar (mean ≤$0.05 → $600/month) | 135× under | 6.8× under |
| vs ceiling ($0.50 → $6,000/month) | 1,350× under | 68× under |

¹ Caching only applies if the fixed prompt meets the model's minimum cacheable length, so the uncached figure is the planning number. Batch pricing doesn't apply: an agent is waiting on each ticket.

**What this means:** model cost won't decide this pilot. Both sizes are far below the bar, so the choice is made on accuracy (D3) and data location (D4).

### Turned-down designs, priced the same way
| Design | Small | Large | Note |
|---|---|---|---|
| **Agent loop** (D5): 6 turns, context grows 2,100 → 8,100 tokens (30,600 in total), 1,200 out | $0.0037 | **$0.0732** | Large-model agent breaks K6 (mean ≤$0.05); 6 sequential calls multiply latency; paths vary |
| **Whole policy corpus in every prompt** (D2): +5,600 tokens | +$0.00056 | +$0.0112 | Cheap, but invites free-text policy answers and pays for 12 docs to read one rule |
| Same, cached | +$0.000056 | +$0.00056 | |
| **Top-3 retrieved sections** (D2): +600 tokens | +$0.00006 | +$0.0012 | Only needed for open policy questions; we quote, not generate |

### Self-host break-even (D4)
Break-even tickets/day = (GPU $/hour × 24) ÷ API cost per ticket = ($0.80 × 24) ÷ cost = $19.20 ÷ cost.

| Against | Break-even | vs 400/day today |
|---|---|---|
| Small API model ($0.00037) | ≈52,000 tickets/day | 130× today's volume |
| Large API model ($0.0074) | ≈2,600 tickets/day | 6.5× today's volume |

That's before an engineer's time, a spare GPU for failover, re-testing at every model upgrade, and the usually lower accuracy of a small open model. Measured GPU throughput would only matter above these volumes. **Self-hosting buys control, not savings, here.**

### Speed
- Designed answer length: 250 output tokens (a form, not prose). Output length and model size drive latency.
- Expected single-call time: small model ~1–2 s, large ~3–6 s [E: Abi, to be measured at G1, 3 runs × 52 cases].
- Lookups, rules and templates: well under 1 s on local data [E].
- K5 bar: P95 ≤30 s per decision pack leaves wide headroom. The real bar should come from agents (Q26).

---

## 4. Boardroom reply

**Meera's question:** "Can the AI handle tickets end to end and click the ERP buttons itself?"

> Meera, the real question is who catches a mistake. Our answer: the model reads, code decides, a person approves. Your ERP checks almost nothing, so an AI clicking "submit" would repeat last quarter's $1.42M in incidents, only faster. Reading tickets is where AI helps, and it's cheap: about four hundredths of a cent per ticket on a small model, under $5 a month at 400 tickets a day. We won't pick a model on reputation. We'll test a small and a large one on 40 real cases Marcus signs off, and take the cheapest that passes. You'll have that result by 7 December.

(103 words)

---

## 5. Open questions / week-1 tasks
New items continue the register in `discovery/05_SCOPING_PACK.md`.

| Q | Question | Owner | Due | Decision |
|---|---|---|---|---|
| Q6 (existing) | Written data policy: may ticket text go to an LLM, in which place and region? | Data-privacy officer (via Meera) | 12-05 | D4 |
| **Q24** | API gaps: no sensor-log or staff endpoints; no idempotency keys; approver IDs trusted as free parameters; no Security or Carrier Claims queue. Confirm, and plan for Phase 2 | IT/ERP API owner (named via Q2) | 12-05 | D5 |
| **Q25** | Which cloud accounts does Northstar already have approved (AWS / Google Cloud / Azure)? Is Claude on Bedrock or Vertex AI already cleared, and in which regions? | IT Security + data-privacy officer | 12-05 | D4 |
| **Q26** | How long will an agent wait for a decision pack before it slows them down? (asked during the Q23 timing sessions) | Daniel Carter + Tier-1 agents | 12-04 | D6 |
| **Q27** | What do real tickets look like: length, reply threads, signatures, attachments (logger PDFs, photos)? | Vikram Nair | 12-03 | D3 |
| Q23 (existing) | Time ≥40 tickets and shadow 5, which also gives the Option A baseline | Daniel Carter | 12-02 | D6 |
| Q21 (existing) | Who owns the system after 12-29, including model config and re-testing on upgrades? | Meera Krishnan | 12-07 | D3, D6 |

---

## Red-flag check
| Red flag | Status |
|---|---|
| Fine-tuning "so it knows our documents" | Turned down (D2) |
| An agent where the steps can be written down | Workflow (D5) |
| Own GPUs with no volume, rule or connectivity reason | Turned down; break-even shown (D4) |
| A model named with no test behind it | Two candidates, chosen by test at G1 (D3) |
| "Accuracy" with no cost or speed | Three numbers (D6) |
| A never-event enforced by a prompt | Every enforcer is code, a missing tool, or a person (§2) |
| A cost figure with no dated price source | Prices sourced and dated 2026-12-12 (§3) |
| An LLM where a rule, form field or non-language model would do | Rules in code; Option A baseline tests whether the model earns its place (D1) |
| Jargon the sponsor would have to look up | Boardroom reply uses none |
