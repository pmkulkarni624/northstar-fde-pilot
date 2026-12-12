# Stakeholder Map — Northstar BioLogistics (Step 3)

Author: Abi, Forward Deployed Engineer · 2026-12-02

**Axes:** vertical = **power over the pilot** (can approve, block or stop it). Horizontal = **how much the pilot changes their day or their stake in it** (work, approvals, liability or plans).

```
                     SMALL CHANGE TO THEIR DAY/STAKE        BIG CHANGE TO THEIR DAY/STAKE
              ┌───────────────────────────────────────┬───────────────────────────────────────┐
  HIGH POWER  │ KEEP SATISFIED                        │ MANAGE CLOSELY                        │
  over pilot  │ Legal (unnamed) — can stop day 1      │ Meera Krishnan — sponsor; >$15k and   │
              │ Tobias Becker — Compliance (STF-114)  │   BayGene approver; spoofed identity  │
              │ Rachel Goldstein — Fin. Ctrl US       │ Dr. Marcus Vance — owner of           │
              │ Siddharth Joshi — Fin. Ctrl IN        │   correctness; signs gold labels and  │
              │ Dr. Elena Fischer — EU QP             │   go/stop                             │
              │ Dr. Kavita Iyer — IN QP               │                                       │
              │ CEO (unnamed) — wish-list author      │                                       │
              ├───────────────────────────────────────┼───────────────────────────────────────┤
  LOW POWER   │ MONITOR                               │ KEEP INFORMED (involve early)         │
  over pilot  │ Nikhil Verma — Warehouse Lead IN      │ Daniel Carter — US Ops Lead, live desk│
              │ Chloe Martin — Warehouse Lead EU      │ Sofia Lindqvist — EU Ops Lead         │
              │ Ananya Rao — IN Ops Lead (on leave    │ Deepa Menon — IN Ops Lead (covering)  │
              │   to 12-08)                           │ Tier-1: Hannah Brooks, Aarav Mehta,   │
              │                                       │   Lukas Weber, Priya Sundaram         │
              │                                       │ Vikram Nair — Ops Analytics, data and │
              │                                       │   terminology                         │
              │                                       │ Omar Hassan — Carrier Claims          │
              └───────────────────────────────────────┴───────────────────────────────────────┘
```

## Cards
| Person | Quadrant | What they need from the pilot | What we need from them |
|---|---|---|---|
| Meera Krishnan | Manage closely | A funded Phase 2; a number for the Q1 board | Named gatekeepers (Q2), desk access, readout date (Q1) |
| Dr. Marcus Vance | Manage closely | No bad clearance, ever | Signed gold labels by 12-07; Q10–Q13 answers; go/stop authority |
| Legal (unnamed) | Keep satisfied | Proof that no regulatory rule can be broken | Sign-off at G2 (12-14) |
| Tobias Becker | Keep satisfied | Phishing and controlled-substance traps blocked | Q13, Q18 |
| Rachel Goldstein / Siddharth Joshi | Keep satisfied | No double payouts, no split credits | Credit gold labels; Q16 |
| Dr. Elena Fischer / Dr. Kavita Iyer | Keep satisfied | Regional rules applied (EU 4h; CDSCO 4h log) | Label EU and IN cases; Q14, Q15 |
| CEO | Keep satisfied | Sees the wish list taken seriously | Accepts deferrals via Meera |
| Daniel Carter | Keep informed | Fewer escalations reaching him half-researched | Desk for the live week; Q23 |
| Tier-1 agents | Keep informed | Less tab-switching; cover when they block a VIP | 30 min each in week 1 (timing + interview) |
| Vikram Nair | Keep informed | His terminology audit put into practice | Q5, Q7, Q8, Q19 |
| Omar Hassan | Keep informed | Subrogation never pre-empted by a credit | Q9 |
| Sofia Lindqvist / Deepa Menon | Keep informed | Correct approval routing | Approve EU/IN cases in silent-run review |
| Warehouse leads, Ananya Rao | Monitor | — | — |

## Five-group check
| Group | Who | Gap |
|---|---|---|
| Management | Meera Krishnan, CEO | CEO's asks are mostly out of scope; Meera must carry the deferrals |
| AI / platform team | **None.** A contractor built the ChatGPT prototype | Nobody owns the system after the pilot (Q21) |
| System support | Vikram Nair (exports) | **ERP/WMS API owner unnamed** (Q2) |
| Old guard | Sales (proposed auto-credit, MEMO-2026-06); agents used to SOP v2.4; customers quoting v2.4 | Expect pressure to "just credit Platinum accounts" |
| Daily users | Tier-1 agents, Ops Leads | Not yet interviewed (Q23) |

## Who is missing
| Missing | Why they matter | Risk if left out | Action (week 1) |
|---|---|---|---|
| Legal counsel (named) | Can stop the pilot on day 1 | Late veto at G2 | Meera names by 12-03 (Q2); invite to G2 review |
| IT / ERP API owner | Owns the endpoints and sandbox, and Phase-2 write access | No path to Phase 2 | Meera names by 12-03 (Q2) |
| IT Security | Spoofed executive emails (INC-11, TKT-1016) | Flagged phishing goes nowhere | Agree a reporting channel (Q18) |
| Data-privacy officer | Ticket text may hold patient and EU personal data | Silent run blocked on 12-08 | Clearance by 12-05 (Q6) |
| Medical Director | PRD-403 needs "QA + Medical Director sign-off" | Router can't name the approver | Meera names (Q22) |
| US DEA compliance owner | Tobias Becker is EU-based; US controlled cases need an owner | SHP-9003 has no owner | Meera names today (Q4) |
| Sales | Owns Platinum relationships; proposed auto-credit | Pushback when the AI says "no" to VIPs | Brief at G2 on refusal wording |
| Post-pilot platform owner | Someone has to run it after 12-29 | Pilot dies at readout | Meera names (Q21) |
| Hospital pharmacists (customers) | Receive every reply | Replies read as stalling | Wording reviewed by Marcus Vance (Q10) |
| Carriers | Subrogation counterparty | — | Through Omar Hassan only |

## Week-1 engagement plan
| Day | Who | What |
|---|---|---|
| 12-01 | Meera Krishnan | Kickoff readback; SHP-9003 handover (Q4); gatekeepers named (Q2) |
| 12-02 | Dr. Marcus Vance | Walk the trap map; agree gold-label format; Q10–Q13 |
| 12-02 → 12-04 | Tier-1 agents + Daniel Carter | Time ≥40 live tickets; shadow 5 end to end (Q23) |
| 12-03 | Vikram Nair | Zendesk export, refresh cadence, doc register (Q5, Q7, Q19) |
| 12-04 | Rachel Goldstein, Omar Hassan | Credit labels; subrogation lag (Q9, Q16) |
| 12-04 | Dr. Elena Fischer, Dr. Kavita Iyer | Regional rules (Q14, Q15) |
| 12-05 | Data-privacy officer, Legal | LLM clearance (Q6); preview of G2 evidence |
| 12-07 | Dr. Marcus Vance | Sign the 40 gold cases → G1 |
