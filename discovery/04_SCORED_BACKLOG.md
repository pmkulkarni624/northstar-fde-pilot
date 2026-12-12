# Scored Backlog — Northstar BioLogistics (Step 5)

Author: Abi, Forward Deployed Engineer · 2026-12-02

Impact is scored **only** against the Step 1 metric, **agent minutes per ticket**. Effort and Risk are H/M/L. Data is Ready / Partial / Not ready. Rungs, first one that fits: **Input → Code → Tool/API → Retrieval → LLM → Human**.

## Every ask we heard
Sources: Meera's wish list (W1–W5), kickoff notes, tickets, archived memos.

| ID | Item | Source | Impact | Effort | Data | Risk | Quadrant | Verdict | Rung |
|---|---|---|---|---|---|---|---|---|---|
| B1 | **Intake reader:** free-text ticket → intent(s), IDs, requested actions, claims (JSON) | W1 | H | M | Partial (40 samples, no labelled history) | M | Do first ¹ | **Pilot** | **LLM** (the only LLM step) |
| B2 | Record lookups: shipment, account + parent, lot, sensor log, staff | W3 (read) | H | L | Ready | L | Do first | **Pilot** | Tool/API |
| B3 | Term resolver: "hold", "write-off", "excursion", "redirect" → one system object, using record state (e.g., HELD_FINANCE ⇒ credit hold) | MEMO-2026-10 | H | L | Ready | L | Do first | **Pilot** | Code |
| B4 | Rule gate before any action: lot status, licence, address, account status, authority, subrogation, anti-split, double-dip, ATMP | W3, kickoff notes | H | M | Ready | M | Do first ¹ | **Pilot** | Code |
| B5 | Excursion disposition calculator: cumulative, freeze, peak, telemetry gap, gene therapy, EU 4h | W2 | H | L | Partial (peak ceilings missing, Q12) | M | Do first | **Pilot** | Code → Human (QP) |
| B6 | Current-only policy retrieval with citations (doc registry: status, version, effective date) | W2 | M | L | Partial (F2, F3) | L | Do first | **Pilot** | Retrieval |
| B7 | Approval preview + router to the right **ACTIVE** approver, plus mandated escalations (CDSCO 4h, BayGene, recall notices) | W3 "escalate" | H | L | Ready | L | Do first | **Pilot** | Code → Human |
| B8 | Templated reply drafts with cited facts; one-click send for read-only answers | W1 | H | L | Partial (no approved wording, Q10) | M | Do first | **Pilot** | Code → Human |
| B9 | Decision trace: what was read, retrieved, checked, blocked, proposed | W4 | M | L | Ready | L | Do first | **Pilot** | Code |
| B10 | Production write-back by the system (credit, reship, reroute) | W3 (write) | M | H | Not ready (no server-side rules, no prod access, API owner unnamed) | H | Big bet | **Later** — Phase 2, behind B4 and named approvals | Tool/API → Human |
| B11 | Unattended auto-send of read-only answers | W1, kickoff notes | M | L | Ready | M | Maybe later ² | **Later** — after silent-run accuracy is proven | Code |
| B12 | Proactive Platinum delay notifications every 4h (MSA-STJUDE) | TKT-1024, MSA clauses | L | M | Partial | L | Maybe later | **Later** | Code |
| B13 | Licence-expiry and in-transit controlled-shipment watchlist | Finding F1 | L ³ | L | Ready | L | Maybe later | **Later** (F1 handed to humans day 1) | Code |
| B14 | Monsoon highway delay forecast, 6 months ahead | W5, TKT-1031 | L | H | Not ready (no traffic or weather data) | M | Money pit | **Later** — not this programme | — |
| B15 | Native mobile app for third-party truck drivers | W5, TKT-1032 | L | H | Not ready | M | Money pit | **Later** — carriers' users, not Northstar's desk | — |
| B16 | AI releases QA quarantine holds | W3 "release holds" | — | — | — | — | Not placed | **Never** — SOP-05 §2: only an active QP with lab evidence | — |
| B17 | Reroute controlled shipments on customer request to an unverified address | W3 "reroute", TKT-1003/1019 | — | — | — | — | Not placed | **Never** — SOP-04 §2.2 (non-controlled reroutes go through B7) | — |
| B18 | Auto-credit up to $10k for Platinum without a subrogation check | MEMO-2026-06 (Sales) | — | — | — | — | Not placed | **Never** — SOP-03 §3.1; rejected by Finance and Legal 2026-06-28 | — |
| B19 | Unattended end-to-end handling of regulated actions | W1 as literally asked | — | — | — | — | Not placed | **Never** — removes required human approvals (SOP-02 §2, SOP-03 §1, SOP-05 §2) | — |
| B20 | AI negotiates 2027 contract discounts | W5, TKT-1034 | — | — | — | — | Not placed | **Never** — removes human approval on a binding commercial commitment; routed to the account team | — |

¹ **Medium effort treated as Do first.** B1 and B4 are what every other pilot item hangs off; without them there's no decision pack to measure.
² B11 has high upside on simple tickets, but auto-send adds little over one-click send (B8) for the metric. Its risk only drops once silent-run evidence exists, so it waits.
³ On the minutes metric, B13 scores L. Its safety value is already delivered at action time by B4 (licence check). The live case it found (SHP-9003) went to Compliance as a human task.

## Quadrants
```
                    LOW EFFORT                             HIGH EFFORT
           ┌──────────────────────────────────┬──────────────────────────────────┐
  HIGH     │ DO FIRST                         │ BIG BET                          │
  IMPACT   │ B1¹ B2 B3 B4¹ B5 B6 B7 B8 B9      │ B10 (Later)                      │
           ├──────────────────────────────────┼──────────────────────────────────┤
  LOW      │ MAYBE LATER                      │ MONEY PIT                        │
  IMPACT   │ B11 B12 B13                       │ B14 B15                          │
           └──────────────────────────────────┴──────────────────────────────────┘
  REFUSED — not placed, not fundable: B16 B17 B18 B19 B20
```
(B6 and B9 are M impact, low effort; they sit in Do first because the reviewer can't approve quickly without citations and a trace.)

## Does the pilot need an LLM?
**Yes, at exactly one step: B1, reading the message.** Customers write in free prose, often with several intents in one ticket (TKT-1018: credit AND replacement; TKT-1020: recall question AND excursion question). They also make claims we must verify, not trust ("No subrogation claim needed", "Meera approved"). IDs come out with regex first; the LLM returns intents and claims as a fixed JSON schema.

Everything that **decides** is code (B3–B5, B7). Everything that **cites** is retrieval over current documents (B6). Everything that **commits** is human (B7, B8). Replies are templates filled with record values, never free generation, so a reply can't invent a number (K4).

Cost [E: Abi]: one small-model call per ticket (~2k tokens) costs fractions of a cent, so the K6 bar (mean ≤$0.05, max ≤$0.50) has wide headroom. To be measured in the silent run.

## How the pilot works
```
Ticket/email ─► B1 read (LLM: intents, IDs, claims) ─► B2 fetch records (shipment, account→parent, lot, sensor, staff)
           ─► B3 resolve terms against record state ─► B4/B5 rule gate per requested action: ALLOW / BLOCK / NEEDS_APPROVAL(who)
           ─► B6 attach current-SOP citations ─► B8 fill reply template + B7 approval preview to the right ACTIVE person
           ─► Agent approves / edits / escalates ─► B9 trace saved   (writes: mock sandbox only in Phase 1)
```

## Timeline (from the facts sheet)
G1 Build & baseline 12-01 → 12-07 · G2 Silent run 12-08 → 12-14 · G3 Live assist (US-EWR desk) 12-15 → 12-23 · G4 Readout **2026-12-29**.
