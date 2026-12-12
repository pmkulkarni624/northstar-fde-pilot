# Discovery Memo — Northstar BioLogistics

**To:** Meera Krishnan, VP Operations · **Owner of correctness:** Dr. Marcus Vance, QA
**From:** Abi, Forward Deployed Engineer · **Date:** 2026-12-02 · **Data snapshot:** 2026-12-01
Tags: [M] measured · [E: name] estimate · [?] unknown → week-1 question (Q-number, full register in `05_SCOPING_PACK.md`)

## Step 1 — The ask, read back

| Element | What we heard |
|---|---|
| Solution already picked (parked) | "AI that reads and handles tickets end to end and clicks ERP/WMS actions" |
| Hidden metric | Agent minutes per ticket: 25–50 min for tricky tickets [E: Meera]; 40–50% of tickets are simple [E: Meera] |
| Pressure (why now) | 12 incidents, $1.42M in Q3–Q4 [M]; a ChatGPT prototype caused one of them (INC-04) [M] |
| Deadline | 4-week pilot from 2026-12-01; Q1 board review (exact date [?], Q1) |
| Scope | 4 hubs, 35 customer networks, 400+ tickets/day [E: Meera]; ≤$0.50 per ticket [E: Meera] |
| Risk already visible | Legal will stop the pilot over one regulatory breach [E: Meera]; the ERP API enforces almost no rules server-side [M: API spec] |

**The problem, without technology:** agents lose 25–50 minutes on a tricky ticket assembling facts from six places, and when they skip one check, Northstar ships, credits or clears something it shouldn't.

## Evidence
| Claim | Tag |
|---|---|
| All 12 incidents ($1.42M) were a skipped check on a fact already in a system export or a current SOP; none needed better language understanding | [M] incident log × SOPs |
| Each of the 12 incidents has a matching ticket in the 35-ticket sample | [M] |
| Of the 21 sample tickets asking for an action or a clearance, 17 must not proceed as asked | [M] trap map |
| 11 of 35 sample tickets are read-only lookups (31%), but the sample is trap-heavy, so it isn't the real mix | [M] / real mix [?] Q5 |
| Excursion maths, versions and regional rules alone account for $453k across 5 incidents | [M] |
| Structured exports are internally consistent (no orphans; values reconcile) | [M] scripted check |
| A Schedule-II shipment (SHP-9003) is in transit right now to a facility whose own DEA licence expired 2026-11-18 | [M] accounts.csv, shipments.csv |

## The real cause
This isn't a reading problem. It's a **checking problem**. The rules are written down and the facts are in the exports, but nothing joins them before someone clicks submit, and the API won't stop a bad call. Words like "hold" and "write-off" mean different things to different teams, so the wrong check gets run (INC-10). A larger model doesn't fix that. A rule gate that runs before every action does.

## Visible risks
1. **Live exposure (F1):** SHP-9003 to ACC-009. Handed to humans today (Q4); this is not a pilot item.
2. Stale documents sit beside current ones, and file names don't show which is which (F2, F3).
3. The subrogation flag may lag the breach, which opens a double-payout window (F5, Q9).
4. Release authority is defined differently in two documents (F6, Q13).
5. Some rules exist only in product notes (F7, Q11); peak-temperature ceilings are missing for some classes (F8, Q12).
6. Ticket text may contain patient details and EU data; clearance to send it to an LLM is unknown (Q6).

## Unknowns → week-1 tasks (top 8 of 23)
| Q | Question | Owner | Due |
|---|---|---|---|
| Q4 | Intercept or hold SHP-9003 (ACC-009 licence expired)? | Meera Krishnan + US DEA compliance owner | 12-01 |
| Q2 | Name Legal counsel, IT/ERP API owner, IT Security contact | Meera Krishnan | 12-03 |
| Q6 | May ticket text go to an LLM, and in which tenant or region? | Data-privacy officer (via Meera) | 12-05 |
| Q10 | Can Ops send a "within budget, usable" statement after the check, or does every one need a QP? | Dr. Marcus Vance | 12-04 |
| Q13 | Is STF-114 (Compliance Officer) a quarantine-release authority? | Dr. Marcus Vance + Tobias Becker | 12-04 |
| Q9 | Why are SHP-9008 and SHP-9009 terminal >$5k with no subrogation claim? Typical flag lag? | Omar Hassan | 12-04 |
| Q5 | Two weeks of Zendesk categories and timestamps; real simple-ticket share | Vikram Nair | 12-03 |
| Q1 | Exact Q1 board date; readout on 12-29 or pull to 12-23? | Meera Krishnan | 12-03 |

## Direction
Build **one workflow**: inbound ticket → checked decision pack → agent approves. A small LLM reads the ticket (the only LLM step). Code fetches the records, resolves the ambiguous terms against record state, and runs every SOP check. Retrieval cites current documents only. A human approves every write and every usability statement. **No production writes in Phase 1.**

Success metric: **agent minutes per ticket, −50% vs the week-1 baseline; tricky tickets 25–50 → ≤10 min**, with zero never-event breaches, read out **2026-12-29**.

Defer production write-back, monsoon forecasting and the driver app. Refuse AI quarantine release, controlled reroutes to unverified addresses, auto-credit without a subrogation check, unattended regulated actions, and autonomous contract negotiation.
