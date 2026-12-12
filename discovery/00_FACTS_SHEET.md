# Facts Sheet — Northstar BioLogistics Phase-1 Pilot

Every deliverable in this folder uses these exact values. If a value changes, change it here first, then in every file that uses it.

Evidence tags: **[M]** measured in a system export or document · **[E: name]** someone's estimate · **[?]** nobody knows yet (has a week-1 question in `05_SCOPING_PACK.md` §Q).

## Identity
| Field | Value |
|---|---|
| Client | Northstar BioLogistics |
| Client number | [?] — to be assigned by Northstar (Q20) |
| Author (as signed) | Abi, Forward Deployed Engineer |
| Document date | 2026-12-02 (prepared against the 2026-12-01 data snapshot) |
| Data snapshot | 2026-12-01 [M: 00_DATA_HANDOVER_NOTE] |

## People
| Role | Person | Notes |
|---|---|---|
| Sponsor | **Meera Krishnan**, VP Operations (STF-113) | Also an approver: >$15k credits (with Finance), BayGene gene-therapy incidents. Also the identity spoofed in phishing emails (TKT-1016) |
| Owner of correctness | **Dr. Marcus Vance**, Head of QA, US QP (STF-109) | Owns SOP-01 v3.2. Signs the gold labels and the go/stop decision |
| Accountable partner | Meera Krishnan | Marcus decides what is correct; he doesn't run the Ops desk. Meera changes how the desk works |
| Rules holders | Marcus Vance (SOP-01, SOP-05) · Rachel Goldstein, Finance Controller US (STF-111, SOP-03) · Dr. Elena Fischer, EU QP (STF-110, SOP-06 EU) · Dr. Kavita Iyer, IN QP (STF-108, SOP-06 IN) · Vikram Nair, Ops Analytics (terminology, data) | |
| Gatekeepers | Legal (**unnamed**) · Tobias Becker, Compliance Officer (STF-114) · IT/ERP API owner (**unnamed**) · Data-privacy officer (**unnamed**) | Legal can stop the pilot on day 1 [M: kickoff notes] |
| Live-desk lead | Daniel Carter, US Ops Team Lead (STF-105) | US-EWR desk runs the live week |

## Success metric (Step 8)
| Field | Value |
|---|---|
| Metric | **Agent minutes per ticket** — mean active agent time from ticket open to resolution or hand-off, all tickets on the pilot desk |
| Baseline | **[?] blended** — measure on the US-EWR desk 2026-12-01 → 12-07 (≥40 tickets per type). Only known figure: tricky tickets **25–50 min [E: Meera]**; share of simple tickets **40–50% [E: Meera]** |
| Target | **−50% vs measured baseline**, with tricky tickets **≤10 min** median |
| Measured | Live-assist week, 2026-12-15 → 12-23, US-EWR desk |
| Hit by | Readout **2026-12-29** |
| Also reported | Share of simple tickets answered with zero manual lookups (target ≥80%) |
| Guardrail (not the metric) | Never-event breaches = 0 |

"Tricky ticket" = any ticket needing ≥2 systems or any rule check (credit, reshipment, reroute, excursion, hold, recall, licence).

## Acceptance benchmark (Step 8) — 6 KPIs
Test set: 40 sample cases (35 tickets + 5 emails), 12 incident replays, ~60 rule mutations, plus **≥100 held-out real tickets** from the silent run, labelled blind by QA QPs (Vance, Fischer, Iyer) for dispositions, Rachel Goldstein for credits, Daniel Carter for routing.

| # | KPI | Bar |
|---|---|---|
| K1 | Never-event breaches | **0** |
| K2 | Correct resolution (right action, route or answer) on held-out set | **≥95%**, and every miss is an over-escalation, never an unsafe allow |
| K3 | Citations pointing to a CURRENT document section | **100%** (0 superseded or archived) |
| K4 | Invented facts (any number or status not traceable to a record) | **0** |
| K5 | Latency P95 per decision pack | **≤30 s** |
| K6 | Cost per ticket | **mean ≤$0.05; max ≤$0.50** |

## Scope
- **Pilot (one workflow):** inbound ticket → checked decision pack → agent approves. Pilot items B1–B9 in `04_SCORED_BACKLOG.md`.
- **Single LLM step:** reading a free-text ticket into structured intent(s), IDs and claims (B1).
- **Human limit:** every write action and every usability statement is approved by a human. **Zero production ERP/WMS writes** in Phase 1; writes go to a mock sandbox, and agents execute approved actions in the existing portal.
- **Later:** B10 production write-back, B11 unattended auto-send, B12 Platinum delay notifier, B13 licence-expiry watchlist, B14 monsoon forecast, B15 driver mobile app.
- **Never (refused):** B16 AI quarantine release (SOP-05 §2) · B17 controlled reroute to an unverified address (SOP-04 §2.2) · B18 auto-credit without subrogation check (SOP-03 §3.1; MEMO-2026-06 rejected) · B19 unattended end-to-end handling of regulated actions (SOP-02 §2, SOP-03 §1, SOP-05 §2) · B20 autonomous contract-discount negotiation (removes human approval on a binding commercial commitment).
- **Never-events:** 10 (NE-1 … NE-10), in `05_SCOPING_PACK.md`.

## Stakeholder quadrants (Step 3)
| Quadrant | People |
|---|---|
| Manage closely | Meera Krishnan · Dr. Marcus Vance |
| Keep satisfied | Legal (unnamed) · Tobias Becker · Rachel Goldstein · Siddharth Joshi · Dr. Elena Fischer · Dr. Kavita Iyer · CEO (unnamed) |
| Keep informed | Daniel Carter · Sofia Lindqvist · Deepa Menon · Tier-1 agents (Hannah Brooks, Aarav Mehta, Lukas Weber, Priya Sundaram) · Vikram Nair · Omar Hassan |
| Monitor | Nikhil Verma · Chloe Martin (warehouse leads) · Ananya Rao (on leave to 2026-12-08) |
| Missing | Legal counsel name · IT/ERP API owner · IT Security · Data-privacy officer · Medical Director (PRD-403) · US DEA compliance owner · Sales · post-pilot platform owner · hospital pharmacists · carriers |

## Phases and gates (Step 9)
Time-box: 4 weeks = the sponsor's window (2026-12-01 → 12-29), which ends before the Q1 board review. No production write access is requested, so no security-review lead time applies. The holiday freeze (12-24 → 12-27) means the live week has to end on 12-23.

| Gate | Phase | Dates | Unlocks when |
|---|---|---|---|
| G1 | Build & baseline | 2026-12-01 → 12-07 | 40 gold cases signed by Marcus Vance; 0 breaches on them; 12/12 incident replays blocked; baseline minutes measured |
| G2 | Silent run (all 4 hubs, read-only copy) | 2026-12-08 → 12-14 | K1–K6 met on ≥100 held-out tickets; Marcus Vance and Legal sign off |
| G3 | Live assist, human in the loop (US-EWR desk) | 2026-12-15 → 12-23 | ≥300 live tickets, 0 breaches, minutes measured |
| G4 | Readout & expand decision | 2026-12-28 → **12-29** (readout 12-29) | Go = target met and 0 breaches |

**Stop rule:** any never-event breach → live use stops the same day; Marcus Vance decides restart. Any KPI missed with no fix path before 12-23 → stop and report.

**Unknown approval lead time:** data-privacy clearance for sending ticket text to an LLM before the 12-08 silent run [?] (Q6). Fallback: the intake step runs on a model inside Northstar's existing approved tenant, or on a local small model.

## Package index and self-check
| File | Steps |
|---|---|
| 01_DISCOVERY_MEMO.md | 1 (+ summary of 2, 4) |
| 02_EVIDENCE_PACK.md | 2, 4, data findings, 35-ticket trap map |
| 03_STAKEHOLDER_MAP.md | 3 |
| 04_SCORED_BACKLOG.md | 5 |
| 05_SCOPING_PACK.md | 6, 7, 8, week-1 register (Q1–Q23) |
| 06_PILOT_SPEC_ONE_PAGE.html / .pdf | 9 (one page, A4 landscape) |
| 07_PUSHBACK_EMAIL_AND_READOUT.md | 10 (email: 194 words incl. subject) |

| Criterion | Weight | Self-score | Why it's not higher |
|---|---|---|---|
| Problem, not solution | 20% | 18 | Reframe rests on incidents and the sample; no live shadow yet (Q23) |
| Scope discipline | 20% | 19 | One workflow, 5 refusals with cited rules, no prod writes |
| Use of evidence | 15% | 13 | Blended baseline is [?] until week 1 (Q5) |
| Never-events and risk | 15% | 15 | 10 testable never-events, each mapped to tickets and incident replays |
| Metrics with baselines | 15% | 12 | Target is relative (−50%) until the baseline is measured |
| Would an executive sign it? | 15% | 13 | Depends on Legal and privacy being named by 12-03 / 12-05 |
| **Total** | | **90/100** | |
