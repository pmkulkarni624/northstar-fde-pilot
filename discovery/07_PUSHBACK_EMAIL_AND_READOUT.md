# Pushback Email + Readout Outline (Step 10)

Author: Abi, Forward Deployed Engineer · 2026-12-02

## Email to Meera Krishnan

**Subject:** A smaller pilot you'll see results from on 29 Dec

Meera,

You want an assistant that clears 400+ tickets a day without repeating last quarter's $1.42M in mistakes.

The data says the risk isn't reading emails. All 12 incidents were skipped checks on facts already in your systems. Right now SHP-9003, a Schedule-II order, is in transit to ACC-009, whose own DEA licence expired 18 Nov. Please have someone intercept it today.

My offer is one workflow. AI reads each ticket, code runs every SOP check, and an agent approves the prepared decision. Silent run 8–14 Dec, live on the US-EWR desk 15–23 Dec, readout 29 Dec. Target: half the agent minutes per ticket (tricky tickets from 25–50 to under 10) with zero rule breaches.

Deferred: writing to the production ERP until checks exist server-side; monsoon forecasting and the driver app, which don't touch the desk.
Refused: AI releasing QA holds or negotiating contract pricing. Both need a human signature.

I need three things from you:
1. Marcus to sign 40 test answers by 7 Dec.
2. Named Legal, IT/ERP and data-privacy owners by 3 Dec.
3. Daniel Carter's desk for the live week.

Abi

---

## Readout outline — Tue 2026-12-29
1. **Your goal, in your words:** 400+ tickets a day, 25–50 minutes on the hard ones, $1.42M in Q3–Q4 losses, and Legal's one-breach rule.
2. **What we found:** 12 of 12 incidents were missed checks, not misread emails. Each one replayed through the pilot and was blocked (K1).
3. **The pilot was the shortest provable path:** one workflow, one LLM step, every write approved by a human. Live-week result: agent minutes per ticket vs the week-1 baseline (target −50%; tricky ≤10 min).
4. **Benchmark:** K1–K6 on ≥100 held-out real tickets, with trace walkthroughs of 3 trap tickets (TKT-1002 cumulative excursion, TKT-1006 "release the hold", TKT-1016 spoofed approval).
5. **How it carries forward:** the rule gate and approval router are exactly what Phase 2 production write-back needs (B10). The record lookups and trace support unattended answers (B11) and the Platinum delay notifier (B12). Monsoon forecasting and the driver app stay outside the desk's workflow.
6. **Decision:** Go / Stop against the gate, plus the Phase-2 asks: IT owner, server-side guards, more hubs.
7. **Close:** "You'll see the number by 29 December", and here it is.
