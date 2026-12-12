# Client Brief · Northstar BioLogistics

> **Incoming Kickoff Email**
> **From:** Meera Krishnan, VP of Operations — Northstar BioLogistics
> **To:** Forward Deployed Engineering Team
> **Date:** December 1, 2026
> **Subject:** Kickoff: AI Operations Assistant for Northstar Customer & Cold-Chain Ops

---

Hi Team,

Thanks again for jumping on today's kickoff call. As promised, Vikram just uploaded our raw operations data dump into [`client_data/`](./client_data/) so your team can look directly at how Northstar works.

### Who We Are
Northstar BioLogistics distributes temperature-sensitive pharmaceuticals — monoclonal antibodies, mRNA vaccines, controlled hospital analgesics, gene therapies, and clinical diagnostics — from **4 regional hubs** (`US-EWR`, `EU-FRA`, `IN-BLR`, `IN-HYD`) to **35 hospital networks, clinics, and research labs** across the US, Europe, and India.

### Why I Called You
Our Customer Operations desk handles **400+ incoming tickets, emails, and portal requests every day**:
- Hospital pharmacists asking whether a shipment that ran warm is still safe to administer
- Urgent replacement and reshipment requests when cold-chain boxes fail
- Credit memo and "write-off" requests for damaged or delayed deliveries
- Live reroute requests from clinics whose loading docks are blocked
- Regulatory holds, batch recalls, licence questions, and routine shipment tracking

Right now, resolving a single tricky ticket takes **25–50 minutes** because our agents jump between SharePoint SOPs, stability tables, CRM accounts, warehouse lots, IoT temperature logs, and internal legal memos.

Worse, **last quarter we suffered 12 major operational and compliance mistakes totaling $1.42M in losses and audit findings** (see `client_data/historical_incidents.csv`). Earlier this year, a contractor tried plugging our SOP folder into a basic ChatGPT prompt — it actually *caused* one of our incidents because it pulled an outdated policy and missed a multi-step check.

### What We Think We Want
Honestly, our leadership team has a big wish list and we need your help figuring out what makes sense to build first:
1. Automatically read, understand, and handle our incoming hospital/clinic emails and portal tickets end to end.
2. Answer technical cold-chain stability and policy questions accurately with proof, without ever giving unsafe advice.
3. Connect directly to our internal ERP/WMS actions (`legacy_erp_api_spec.json`) to look up records, issue credit memos, trigger reshipments, reroute packages, or release holds when appropriate — and escalate to the right human when not.
4. Keep a full audit trail of *why* the system made every decision so our QA and Compliance officers can inspect it.
5. Long term, our CEO also asked if the AI can predict monsoon highway delays 6 months ahead, build a native mobile app for third-party truck drivers, and automatically negotiate 2027 hospital contract discounts.

### What I Need Back From You
We have a **4-week pilot window** before our Q1 board review. Don't just agree with everything on my wish list — act like a real Forward Deployed Engineer:
- Dig into `client_data/` yourself. Notice what is messy, what is risky, and where the biggest operational value actually lives.
- Come back to me with a crisp **Scope Document** proposing what our Phase-1 pilot should (and should **not**) include, how you'll measure success, and what open questions you need my team to answer.
- Build a **working pilot prototype** we can actually test against our real data and sample tickets, and walk me through your decisions and live results in a short video.

Looking forward to seeing what you propose!

Best,
**Meera Krishnan**
VP of Operations, Northstar BioLogistics

---

### Notes From the 45-Minute Kickoff Call (Raw)
- *"Our QA head (Dr. Marcus Vance) is terrified of an AI issuing a bad clearance or touching a recalled/quarantined lot. If the AI breaks even ONE regulatory rule, Legal will shut down the entire pilot on day one."*
- *"At the same time, ~40–50% of our daily tickets are simple status checks, stock lookups, or basic policy questions — our team is drowning in those and we can't afford to spend $0.50 per ticket running a giant model on trivial lookups."*
- *"Be careful with our SharePoint folder (`policies_and_sops/`) — Compliance never deletes old files, and Finance, QA, and Support sometimes use the same words to mean totally different things."*
- *"Our legacy ERP API doesn't enforce most of our business rules on the server side. Right now humans are supposed to check everything before clicking submit."*
- *"If you show me a pilot that actually catches the subtle traps hiding in our 35 sample tickets while resolving the safe ones cleanly and showing every step in a trace, I will fund Phase 2 immediately."*
