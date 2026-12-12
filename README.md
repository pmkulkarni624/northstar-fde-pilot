# AI Forward Deployed Engineering — Capstone Assignment

> **Client:** Northstar BioLogistics (Global Cold-Chain Pharmaceutical Distribution)
> **Course:** AI Forward Deployed Engineering — Vizuara on Maven (Sessions 1–4 Synthesis)
> **Assignment Slides:** https://ai-fde-capstone-assignment.vercel.app *(Use `←` / `→` arrow keys)*

---

## Welcome, Forward Deployed Engineer

Over the first four sessions of **AI Forward Deployed Engineering**, you learned the four pillars of shipping real enterprise AI systems:

1. **Session 1 · Discovery & Scoping** — turning a messy customer wish list into a sharp, defensible pilot scope
2. **Session 2 · The 80/20 Rule** — knowing where RAG, SLMs, structured extraction, and disciplined evals drive 80% of real impact
3. **Session 3 · Agent Harnesses** — building safe tools, reliable execution loops, approvals, and state management
4. **Session 4 · Ontologies, Guardrails & Observability** — disambiguating company vocabulary, modeling multi-hop rules, blocking illegal actions before they run, and tracing every decision

**This repository is your client handover package.** There is no starter architecture and no spoon-fed blueprint — just a real-world enterprise brief and a rich, messy operations data dump. Your job is to think like an FDE, scope the pilot yourself, build the working harness, and present it to the client.

---

## What Is in This Repository

| Path | Description |
| :--- | :--- |
| [`CLIENT_BRIEF.md`](./CLIENT_BRIEF.md) | Incoming kickoff email and raw discovery notes from **Meera Krishnan (VP of Operations, Northstar BioLogistics)**. |
| [`ASSIGNMENT.md`](./ASSIGNMENT.md) | Full assignment deliverables, submission instructions, and grading rubric across Sessions 1–4. |
| [`client_data/00_DATA_HANDOVER_NOTE.txt`](./client_data/00_DATA_HANDOVER_NOTE.txt) | Operations analyst handover note explaining the exported data folders. |
| [`client_data/policies_and_sops/`](./client_data/policies_and_sops/) | **14 enterprise documents** — SOPs, product stability handbook, customer MSAs, regional addenda, and internal legal/ops memos. |
| [`client_data/structured_exports/`](./client_data/structured_exports/) | **8 interlinked system exports** — 35 accounts, 28 products, 48 warehouse lots, 60 shipments, 60 IoT temperature logs, 18 staff authority records, regulatory summary, and Northstar's legacy ERP API spec. |
| [`client_data/incoming_tickets/`](./client_data/incoming_tickets/) | **35 realistic incoming tickets** (`tickets_sample_inbox.jsonl`) plus **5 raw `.eml` emails** from hospitals, clinics, and vendors. |
| [`client_data/historical_incidents.csv`](./client_data/historical_incidents.csv) | **12 documented Q3–Q4 2026 incidents** totaling **$1.42M** in compliance fines and financial leakage. |
| [`presentation/`](./presentation/) | Minimal classroom brief slide deck (also live at https://ai-fde-capstone-assignment.vercel.app). |

---

## How to Get Started

1. **Fork or clone** this repository to create your own submission repo:
   ```bash
   git clone https://github.com/RajatDandekar/ai-fde-capstone-assignment.git
   cd ai-fde-capstone-assignment
   ```
2. **Read** [`CLIENT_BRIEF.md`](./CLIENT_BRIEF.md) and [`ASSIGNMENT.md`](./ASSIGNMENT.md).
3. **Explore** `client_data/` thoroughly before writing a single line of code — every clue you need for scoping, architecture, and guardrails is hiding inside the real files.
4. **Build & Submit** your own public GitHub repo containing:
   - `SCOPE_DOCUMENT.md`
   - Your working pilot + enterprise agent harness + evaluation & traces
   - A link to your **8–15 minute walkthrough video** at the top of your `README.md`

---

*All entities, hospital networks, products, lot numbers, incidents, and emails in `client_data/` are fictional training data created for the AI Forward Deployed Engineering course.*
