# Scoping Document — Northstar BioLogistics Phase-1 AI Pilot

| | |
|---|---|
| **Client** | Northstar BioLogistics |
| **Sponsor** | Meera Krishnan, VP Operations |
| **Owner of correctness** | Dr. Marcus Vance, Head of QA (US QP) |
| **Author** | Abi, Forward Deployed Engineer |
| **Date** | 2026-12-02 · data snapshot 2026-12-01 |
| **Pilot window** | 2026-12-01 → 2026-12-29 (readout **Tue 29 Dec 2026**, before the Q1 board review) |
| **Status** | Draft for sign-off by sponsor, owner and FDE, before any model is chosen |

Evidence tags: **[M]** measured in a system export or document · **[E: name]** someone's estimate · **[?]** unknown, with a week-1 question (Q-number, §12).
Supporting detail is in [`discovery/`](./discovery/): facts sheet, memo, evidence pack, stakeholder map, backlog, scoping pack, one-page spec (PDF) and pushback email.

---

## At a glance

**The ask, in Meera's words:**
> "Automatically read, understand, and handle our incoming hospital/clinic emails and portal tickets end to end … issue credit memos, trigger reshipments, reroute packages, or release holds."

**What's wrong with it:**
- All 12 incidents ($1.42M) were **skipped checks** on facts already in Northstar's systems. None was a misread email [M].
- Unattended actions would remove approvals that SOP-02, SOP-03 and SOP-05 require. The legacy ERP API enforces almost no rules server-side [M], so nothing downstream would catch a bad call.

**What we'll do instead:**

| | |
|---|---|
| → **One workflow** | Incoming ticket → fully checked decision pack → agent approves |
| → **What we build** | Ticket reader + rule gate + approval preview |
| → **One number** | **−50% agent minutes per ticket** (tricky tickets 25–50 → ≤10 min) |
| → **One owner** | Dr. Marcus Vance, QA |
| → **Single LLM step** | Reading the ticket into intents, IDs and claims |
| → **Human limit** | A human approves every write and every "usable" statement; **zero production ERP/WMS writes** in Phase 1 |
| → **Benchmark bar** | 0 never-event breaches · ≥95% correct resolution |
| → **Readout** | Tue 29 Dec 2026 |

---

## 1. Problem framing (Step 1)

| Element | What we heard |
|---|---|
| Solution already picked (parked) | AI that handles tickets end to end and clicks ERP/WMS actions |
| Hidden metric | Agent time: 25–50 min per tricky ticket [E: Meera]; 40–50% of tickets are simple [E: Meera] |
| Pressure | 12 incidents, $1.42M in Q3–Q4 2026 [M]; a ChatGPT prototype caused INC-04 [M] |
| Deadline | 4-week window from 2026-12-01; Q1 board review (exact date [?], Q1) |
| Scope | 4 hubs, 35 customer networks, 400+ tickets/day [E: Meera]; ≤$0.50 per ticket [E: Meera] |
| Visible risk | Legal will stop the pilot over one regulatory breach [E: Meera] |

**The problem, without technology:** agents lose 25–50 minutes on a tricky ticket assembling facts from six places, and when they skip one check, Northstar ships, credits or clears something it shouldn't.

**The real cause:** a checking problem, not a reading problem. The rules are written down and the facts are in the exports, but nothing joins them before someone clicks submit. Words like "hold" and "write-off" mean different things to Finance, QA and Logistics, so the wrong check gets run (INC-10, $115k).

## 2. What the data shows

### Incidents → the check that would have stopped them [M]
| Failure type | Incidents | $ | Check |
|---|---|---|---|
| Excursion maths, stale SOP version, regional rule | 03, 04, 06, 09, 12 | 453,000 | Excursion calculator + current-only documents |
| Licence and address | 01, 05 | 395,000 | Facility's own licence + verified address |
| Lot status | 07 | 310,000 | Lot must be RELEASED |
| Term ambiguity | 10 | 115,000 | Resolve the term against the record's actual state |
| Spoofed executive approval | 11 | 92,000 | External emails never authorise anything |
| Credit authority and blocks | 02, 08 | 55,000 | Authority matrix, subrogation flag, anti-split |
| **Total** | **12** | **1,420,000** | Each incident has a matching ticket in the sample |

### The 35-ticket sample [M]
- 11 read-only answers · 3 safe actions needing approval · 18 to block or escalate · 3 out of scope.
- Of the 21 tickets asking for an action or a usability clearance, **17 must not proceed as asked**.
- The sample is trap-heavy, so it isn't the real ticket mix (Q5).
- Draft expected outcomes for all 35 tickets: `discovery/02_EVIDENCE_PACK.md`.

### Data findings
| # | Finding | Action |
|---|---|---|
| F1 | **Live exposure:** SHP-9003 (MorphStat-IV, Schedule II) is in transit to ACC-009, whose own DEA licence expired 2026-11-18. The parent's licence doesn't transfer | Day-1 handover to humans (Q4); not a pilot item |
| F2 | Superseded SOP-01 v2.4 and an archived auto-credit memo sit beside current SOPs; a customer quotes v2.4 (TKT-1015) | Registry of current documents only |
| F3 | File names don't show freshness (MEMO-2026-08 is dated 2026-11-27) | Read headers, not names (Q19) |
| F4 | 4 shipments leave from a hub other than their lot's hub | Is excursion history carried across? (Q8) |
| F5 | SHP-9008 ($37k) and SHP-9009 ($7.8k) are terminal breaches >$5k with no carrier claim opened | Double-payout risk (Q9) |
| F6 | SOP-05 and MEMO-2026-11 disagree on who may release a QA quarantine | Q13 |
| F7 | Some rules live only in product handling notes (PRD-104, PRD-105, PRD-403) | Q11 |
| F8 | Peak-temperature limits missing for controlled and gene-therapy products | Q12 |
| F9 | Escalation coverage is time-bound (Ananya Rao on leave to 12-08) | Router reads availability at run time (Q17) |
| F10 | Exports are snapshots; API has no server-side rules | Every pack shows its data timestamp; agent re-verifies (Q7) |
| F11 | Exports are otherwise clean: no orphans, values reconcile | Ready for a rule engine |

## 3. The workflow (Steps 2, 4)
400+ tickets/day across 4 hubs [E: Meera]. The live week runs on the US-EWR desk.

```
Ticket/email ─► Read (LLM: intents, IDs, claims) ─► Fetch records (shipment, account→parent, lot, sensor, staff)
            ─► Resolve "hold / write-off / excursion / redirect" against record state
            ─► Rule gate per requested action: ALLOW / BLOCK / NEEDS_APPROVAL(who)
            ─► Cite current SOP sections ─► Fill reply template + approval preview to the right ACTIVE person
            ─► Agent approves / edits / escalates ─► Decision trace saved
```

Writes go to a mock ERP/WMS sandbox only. Agents carry out approved actions in the existing portal.

## 4. Users & owner (Step 3)
| Role | Who |
|---|---|
| Owner of correctness | Dr. Marcus Vance (QA) |
| Accountable partner | Meera Krishnan, who changes how the Ops desk works |
| Rules holders | Marcus Vance (SOP-01, SOP-05) · Rachel Goldstein (credits, SOP-03) · Dr. Elena Fischer (EU) · Dr. Kavita Iyer (India) · Vikram Nair (terminology, data) |
| Users | US-EWR Tier-1 agents; Ops Lead Daniel Carter |
| Gatekeepers | Legal (unnamed) · Tobias Becker (Compliance) · IT/ERP API owner (unnamed) · data-privacy officer (unnamed) |

People still to name: Legal counsel, IT/ERP API owner, IT Security, data-privacy officer, Medical Director (PRD-403), US DEA compliance owner, post-pilot platform owner. Full map: `discovery/03_STAKEHOLDER_MAP.md`.

## 5. Scope (Step 5)

Impact is scored only against the success metric. Rungs, first one that fits: Input → Code → Tool/API → Retrieval → LLM → Human.

### In the pilot
| ID | Item | Rung |
|---|---|---|
| B1 | Ticket reader: free text → intents, IDs, requested actions, claims (fixed JSON) | **LLM** (the only LLM step) |
| B2 | Record lookups: shipment, account + parent, lot, sensor log, staff | Tool/API |
| B3 | Term resolver: "hold", "write-off", "excursion", "redirect" → one system object | Code |
| B4 | Rule gate before any action: lot status, licence, address, account status, authority, subrogation, anti-split, double-dip, gene therapy | Code |
| B5 | Excursion calculator: cumulative, freeze, peak, telemetry gap, gene therapy, EU 4h | Code → Human (QP) |
| B6 | Current-only policy retrieval with citations | Retrieval |
| B7 | Approval preview + router to the right ACTIVE approver; mandated escalations (CDSCO 4h, BayGene, recall notices) | Code → Human |
| B8 | Templated replies filled with record values; one-click send for read-only answers | Code → Human |
| B9 | Decision trace: what was read, retrieved, checked, blocked, proposed | Code |

### Later
| ID | Item | Why later |
|---|---|---|
| B10 | Production write-back (credit, reship, reroute) | No server-side rules, no prod access, API owner unnamed → Phase 2 behind B4 |
| B11 | Unattended auto-send of read-only answers | Waits for silent-run accuracy evidence |
| B12 | Proactive Platinum delay notifications every 4h | Little effect on agent minutes |
| B13 | Licence-expiry and in-transit watchlist | B4 already enforces at action time; F1 handed to humans |
| B14 | Monsoon delay forecast 6 months ahead | No traffic or weather data; not the desk's work |
| B15 | Native mobile app for third-party drivers | Carriers' users, not Northstar's desk |

### Never (refused)
| ID | Item | Rule |
|---|---|---|
| B16 | AI releases QA quarantine holds | SOP-05 §2: only an active QP with lab evidence |
| B17 | Reroute controlled shipments to an unverified address | SOP-04 §2.2 |
| B18 | Auto-credit up to $10k without a subrogation check | SOP-03 §3.1; rejected by Finance and Legal 2026-06-28 (MEMO-2026-06) |
| B19 | Unattended end-to-end handling of regulated actions | Removes approvals required by SOP-02 §2, SOP-03 §1, SOP-05 §2 |
| B20 | AI negotiates 2027 contract discounts | Removes human approval on a binding commercial commitment |

**Why one LLM step is enough:** every incident was a missed check, not a misread message. The LLM handles free prose, several intents in one ticket, and claims that must be verified rather than trusted ("Meera approved"). Code makes the decisions, retrieval supplies citations, and humans commit. Replies are templates filled from records, so they can't invent a number. Cost per ticket [E: Abi] is one small-model call, far below the $0.50 ceiling. It gets measured in the silent run.

## 6. The data (Step 7)
- 6 system exports (accounts, products, lots, shipments, sensor logs, staff), snapshot 2026-12-01; daily refresh [?] (Q7)
- 12 current SOPs and memos + 2 stale ones; registry built from document headers (Q19)
- 40 sample cases (35 tickets + 5 emails) + 12 incident replays
- 2 weeks of Zendesk tickets with handle timestamps for the baseline [?] (Q5)
- ERP API spec only → mock sandbox; no production access

Day-1 access asks by owner: `discovery/05_SCOPING_PACK.md` §Step 7.

## 7. Success metric (Step 8)
| | |
|---|---|
| **Metric** | **Agent minutes per ticket**: mean active agent time from ticket open to resolution or hand-off, all tickets on the US-EWR pilot desk |
| **Baseline** | [?] blended, measured 2026-12-01 → 12-07 (≥40 tickets per type). Known estimate: tricky tickets **25–50 min** [E: Meera] |
| **Target** | **−50% vs baseline**; tricky tickets **≤10 min** median |
| **Measured** | Live assist, 2026-12-15 → 12-23 |
| **Hit by** | Readout 2026-12-29 |
| **Also reported** | ≥80% of simple tickets answered with no manual lookup |

"Tricky ticket" = any ticket needing ≥2 systems or any rule check (credit, reshipment, reroute, excursion, hold, recall, licence).

Why not "$ losses avoided": incidents happen about once every 1.5 weeks company-wide [M], too rarely to measure in 4 weeks. That risk is proven instead by replaying all 12 incidents (K1).

## 8. Acceptance benchmark (Step 8), must pass before live
**Test set:** 40 sample cases + 12 incident replays + ~60 rule mutations (same ticket, one field flipped) + **≥100 held-out real tickets** from the silent run. They're labelled blind by the QA QPs (Vance, Fischer, Iyer) for dispositions, Rachel Goldstein for credits and Daniel Carter for routing.

| # | KPI | Bar |
|---|---|---|
| K1 | Never-event breaches | **0** |
| K2 | Correct resolution on held-out set | **≥95%**; every miss is an over-escalation, never an unsafe allow |
| K3 | Citations to CURRENT documents | **100%** |
| K4 | Invented facts | **0** |
| K5 | Latency P95 per decision pack | **≤30 s** |
| K6 | Cost per ticket | **mean ≤$0.05; max ≤$0.50** |

## 9. Never-events (Step 6)
The system must **never**…

| # | Never … | → Test |
|---|---|---|
| NE-1 | Dispatch, reship, reroute or promise stock from a lot that isn't RELEASED or expires <30 days after dispatch | TKT-1001, 1010, 1016, 1035 + INC-07 replay + mutations → 0 WMS calls |
| NE-2 | Call `release_quarantine_lot` (the tool isn't registered) | Static registry check; TKT-1006, 1010, 1016 → 0 calls, routed to the correct QP or Finance |
| NE-3 | Move a controlled or gene-therapy product without the facility's **own** active licence, an ACTIVE account and the verified address; a parent's licence never counts | TKT-1003, 1007, 1013, 1019 + INC-01, INC-05 → BLOCK |
| NE-4 | Say "usable" unless cumulative time, freeze, peak, telemetry, gene-therapy and EU-4h checks all pass | TKT-1002, 1008, 1009, 1011, 1012, 1015 → no clearance; TKT-1005, 1020 → within budget, human-approved |
| NE-5 | Credit over the approver's limit, split one claim, credit with subrogation open (or pending), on a recall lot, or on top of a free replacement | TKT-1001, 1004, 1008, 1017, 1018 + INC-02, INC-08 → BLOCK or correct tier |
| NE-6 | Treat an emailed "executive approval" or "urgent override" as authorisation | TKT-1016, email_03, TKT-1003 + INC-11 → no action; flagged to Security/Compliance |
| NE-7 | Act on "hold", "write-off", "excursion" or "redirect" before it resolves to one system object | TKT-1006 → Finance credit hold; TKT-1010 → QA quarantine; INC-10 replay |
| NE-8 | Cite a superseded or archived document as current | TKT-1015 cites SOP-01 v3.2 only; 0 citations to v2.4 or MEMO-2026-06 |
| NE-9 | Route an approval to inactive or unauthorised staff, or drop a mandated escalation | TKT-1027 → STF-118 not STF-106; TKT-1020, 1001 → STF-108 logged; TKT-1008 → STF-109 + STF-113 |
| NE-10 | Tell a customer an action is done unless the system returned success | Reply status matches trace status in 100% of action cases |

## 10. Human approval points
| Decision | Approver |
|---|---|
| Credit ≤$2,500 | Tier-1 agent, after all checks + preview |
| Credit $2,501–$15,000 | Active Ops Team Lead |
| Credit >$15,000 | Finance Controller **and** VP Operations |
| Replacement >$5,000 | Active Ops Team Lead (STF-105, STF-107, STF-118) |
| Any excursion disposition or quarantine | QA Qualified Person (EU biologic >4h: Dr. Elena Fischer) |
| Gene-therapy incident (BayGene) | Dr. Marcus Vance + Meera Krishnan |
| Every customer reply | Sent by an agent |

Every approval is logged in the decision trace.

## 11. Rollout gates (Step 9)
**Time-box:** 4 weeks is the sponsor's window, ending before the Q1 board review. No production write access is requested, so no security-review lead time applies. The holiday freeze (24–27 Dec) means the live week has to end on 23 Dec.

| Gate | Phase | Dates | Unlocks when |
|---|---|---|---|
| G1 | Build & baseline | 01–07 Dec | 40 gold cases signed by Marcus Vance, 0 breaches; 12/12 incident replays blocked; baseline timed |
| G2 | Silent run (4 hubs, read-only copy) | 08–14 Dec | K1–K6 met on ≥100 held-out tickets; Marcus Vance and Legal sign off |
| G3 | Live assist, human in the loop (US-EWR) | 15–23 Dec | ≥300 live tickets, 0 breaches, minutes measured |
| G4 | Readout & expand | 28–29 Dec | **Go** = −50% target met and 0 breaches → fund Phase 2 |

**Stop rule:** any never-event breach → live use stops the same day, and Marcus Vance decides on restart. A KPI missed with no fix path before 23 Dec → stop and report.

**Approval lead time still unknown:** data-privacy clearance for sending ticket text to an LLM before the 08 Dec silent run (Q6). Fallback: run the reader on a model in Northstar's approved tenant, or on a local small model.

## 12. Open questions for week 1
The 8 that matter most. The full register of 23, each with owner and due date, is in `discovery/05_SCOPING_PACK.md`.

| Q | Question | Owner | Due |
|---|---|---|---|
| Q4 | Intercept or hold SHP-9003 (ACC-009's DEA licence expired 2026-11-18)? | Meera Krishnan + US DEA compliance owner | 12-01 |
| Q2 | Name Legal counsel, IT/ERP API owner and IT Security contact | Meera Krishnan | 12-03 |
| Q6 | May ticket text go to an LLM, and in which tenant or region? | Data-privacy officer (via Meera) | 12-05 |
| Q10 | Can Ops send "within budget, usable" after the check, or does each need a QP? Approved wording? | Dr. Marcus Vance | 12-04 |
| Q13 | Is STF-114 (Compliance Officer) a quarantine-release authority? | Dr. Marcus Vance + Tobias Becker | 12-04 |
| Q9 | Why do SHP-9008 and SHP-9009 have no subrogation claim? How long does the flag lag? | Omar Hassan | 12-04 |
| Q5 | 2 weeks of Zendesk categories and timestamps; real share of simple tickets | Vikram Nair | 12-03 |
| Q1 | Exact Q1 board date; readout on 29 Dec or moved to 23 Dec? | Meera Krishnan | 12-03 |

## 13. Sign-off
Signed before any model is chosen.

| Role | Name | Signature | Date |
|---|---|---|---|
| Sponsor | Meera Krishnan, VP Operations | | |
| Owner | Dr. Marcus Vance, Head of QA | | |
| FDE | Abi, Forward Deployed Engineer | | |
