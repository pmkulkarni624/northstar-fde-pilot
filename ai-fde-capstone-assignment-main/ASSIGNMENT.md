# Capstone Assignment · AI Forward Deployed Engineering (Sessions 1–4)

> **Course:** AI Forward Deployed Engineering (Vizuara on Maven)
> **Covers:** Session 1 (Discovery & Scoping) · Session 2 (The 80/20 Rule) · Session 3 (Agent Harnesses) · Session 4 (Ontologies, Guardrails & Observability)

---

## 1. The Spirit of This Assignment

In the real world, a customer **never** hands a Forward Deployed Engineer a clean technical specification that says *"Build RAG here, route this to an SLM, put an OWL ontology here, and add 8 SHACL rules."*

Instead, a customer gives you:
1. A broad, ambitious, slightly messy business brief ([`CLIENT_BRIEF.md`](./CLIENT_BRIEF.md))
2. A realistic dump of their company's policies, exports, incidents, and incoming tickets ([`client_data/`](./client_data/))

**Every decision from this point forward is yours.**
We intentionally give you **zero starter architecture and zero hints inside the data** about which tools, models, schemas, or guardrails to use. Your job is to investigate the client's data like a real FDE, decide what to build (and what to push back on), build a working pilot + agent harness, and present it convincingly to the customer.

---

## 2. What You Must Build & Submit

You will submit **your own public GitHub repository** containing all four deliverables below, plus a **walkthrough video** linked right at the top of your repo's `README.md`.

### Deliverable 1 · Discovery & Scope Document (`SCOPE_DOCUMENT.md`)
Before writing code, synthesize what you uncovered in `CLIENT_BRIEF.md` and `client_data/` into a crisp, executive-ready Scope Document:
- **Problem Framing & Data Findings:** What real patterns, hidden risks, data hygiene issues, and failure modes did you uncover in Northstar's data and `$1.42M` incident history?
- **In-Scope vs. Out-of-Scope (Phase-1 Pilot Boundary):** Which parts of Meera's wish list belong in the 4-week pilot, and which parts are you deliberately deferring or saying **no** to (and why)?
- **Architecture & 80/20 Trade-Offs:** Explain *why* you chose each component in your system — where do you use **RAG**, where does a fast/cheap **SLM** (or deterministic code) make more sense than a frontier LLM, where do you need an **Ontology / Knowledge Graph / Guardrails**, and where does a **Human-in-the-Loop** stay in charge?
- **Success Metrics & Hard Safety Gates:** Concrete, measurable KPIs (accuracy, zero-tolerance compliance gates, latency, cost per ticket) tied directly to Northstar's business risk.
- **Open Discovery Questions & Assumptions:** The sharpest 5–8 questions you would ask Meera, QA, Finance, and IT before moving from Pilot to Production.

### Deliverable 2 · Working Pilot & Enterprise Agent Harness
Build a clean, runnable pilot in your repository (Python, TypeScript, or your preferred stack) powered by `client_data/`:
- **End-to-End Ticket Resolution:** Ingest real tickets/emails from `client_data/incoming_tickets/` and produce grounded, auditable decisions and responses.
- **Knowledge & Document Grounding:** Handle Northstar's policy library cleanly (watch out for document freshness, regional overrides, product stability specs, and contract clauses).
- **Structured Rules, Semantics & Hard Guardrails:** Ensure company vocabulary, multi-hop entity relationships, and non-negotiable business/regulatory rules are enforced reliably **before** any ERP/WMS action executes (implement a local mock/sandbox layer for the endpoints in `legacy_erp_api_spec.json` so your harness actually runs end to end!).
- **Agent Harness & Safety Controls:** Clean tool interfaces, input validation, safe action gating / approval previews, escalation routing to the right *active* internal staff, and resilience against tricky or adversarial inputs.
- **Observability & Evaluation:**
  - Show clear, inspectable **traces** for every ticket (what the agent retrieved, inferred, checked, blocked, or executed — using Langfuse, LangSmith, OpenTelemetry, or a clean custom trace viewer/JSON trace log).
  - Include an **evaluation script / benchmark table** testing your pilot across the 35 sample tickets (and any edge cases you add) with real pass/fail metrics.
- **Pilot Demo Surface:** A simple, clean way for the customer to see and test your pilot (a minimal web UI, Streamlit/Gradio app, or polished CLI demo).

### Deliverable 3 · Customer-Facing Walkthrough Video (8–15 minutes)
Record a clear screen-share video (Loom, YouTube unlisted, or Google Drive link placed at the top of your `README.md`) presenting your work as if you are briefing **Meera Krishnan & the Vizuara FDE team**:
1. **Your Discovery & Scoping Decisions (2–3 min):** What did you find in the data? What did you put in scope vs. push back on?
2. **Your System Architecture (2–3 min):** Walk through how your RAG, SLM/LLM routing, Agent Harness, Ontology/Guardrails, and Observability fit together — and *why* you made those choices.
3. **Live Demo of the Pilot & Harness (4–6 min):** Run your system live on a mix of routine tickets, multi-hop reasoning tickets, and hard compliance/adversarial traps — showing both the output **and** the observability trace!
4. **Evaluation Results & Production Roadmap (1–2 min):** Share your test results, honest limitations, and what you would tackle in Phase 2.

### Deliverable 4 · Your GitHub Repository
- Clean folder structure, reproducible setup instructions (`README.md`), `.env.example` (never commit real API keys!), your `SCOPE_DOCUMENT.md`, runnable code, evaluation results, and your **Walkthrough Video link** prominently at the top of `README.md`.

---

## 3. How Your Work Will Be Evaluated

This capstone checks whether you can **think and build like a complete AI Forward Deployed Engineer** across all four sessions:

| Dimension | Weight | What Great Looks Like |
| :--- | :---: | :--- |
| **1. Discovery & Scoping (Session 1)** | **25%** | Uncovers the real risks hidden in `client_data/`; draws a sharp, realistic Phase-1 boundary; pushes back thoughtfully on out-of-scope asks; defines concrete safety & ROI metrics. |
| **2. 80/20 AI Engineering (Session 2)** | **20%** | Thoughtful separation of concerns: clean RAG without stale-doc leaks, smart use of SLMs/routing/deterministic code for cost & latency, disciplined automated evaluation. |
| **3. Agent Harness Design (Session 3)** | **20%** | Safe, well-typed tool layer over the ERP actions; clean preview/approval & escalation mechanics; zero silent failures or unauthorized state mutations. |
| **4. Ontology, Guardrails & Observability (Session 4)** | **25%** | Resolves cross-department terminology ambiguity, models multi-hop relationships/inheritance cleanly, enforces hard rules deterministically before tool execution, and provides crystal-clear decision traces. |
| **5. Customer Demo & Video Communication** | **10%** | Clear executive storytelling, honest engineering trade-offs, live proof on tricky tickets (not cherry-picked easy ones), and a clean, reproducible GitHub repo. |

---

## 4. Practical Ground Rules
- **Choose your own tools & stack:** Use any LLM/SLM provider (Anthropic, OpenAI, Gemini, Ollama/local SLMs, Groq, etc.), any RAG/graph/SHACL libraries (`rdflib`, `pyshacl`, `owlrl`, Neo4j, SQLite, Pydantic, etc.), and any observability tool.
- **No paid infrastructure required:** Everything can run cleanly on your laptop against the provided local files and a local mock ERP state.
- **Do not commit secrets:** Keep API keys in `.env` (already in `.gitignore`).
- **Own your decisions:** There is no single "one right answer." Two brilliant FDEs may build different architectures — what matters is that your decisions are grounded in the data, defended clearly, and proven with real evals and traces.
