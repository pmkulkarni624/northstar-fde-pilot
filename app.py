"""Streamlit demo for the Northstar pilot. Display only: everything it shows comes from northstar_pilot and eval.

    streamlit run app.py
"""

from dotenv import load_dotenv

load_dotenv()

import pandas as pd
import streamlit as st

from northstar_pilot import demo, llm

# outcome -> (marker, row colour)
OUTCOMES = {"ANSWER": ("🟢", "#d9f2df"), "PREVIEW_WRITE": ("🟡", "#fff1c2"),
            "BLOCK_AND_ESCALATE": ("🔴", "#f9d6d5"), "OUT_OF_SCOPE": ("⚪", "#e8e8e8")}

st.set_page_config(page_title="Northstar pilot", layout="wide")


@st.cache_data(show_spinner=False)
def results_text(path: str, modified: float) -> str:
    return open(path, encoding="utf-8").read()


def workspace() -> demo.Workspace:
    if "ws" not in st.session_state:
        with st.spinner("Loading the data and running the inbox (no model calls)…"):
            ws = demo.Workspace()
            ws.run_all()
        st.session_state.ws = ws
    return st.session_state.ws


def plain(text: str) -> None:
    """Ticket text, replies and rule messages are shown as text, never rendered as markdown."""
    st.code(text or "", language=None, wrap_lines=True)


def markdown(text: str) -> None:
    st.markdown(text.replace("$", "\\$"))


def label(ticket_id: str) -> str:
    run = ws.runs.get(ticket_id)
    mark = OUTCOMES[run.out["decision"]["outcome"]][0] if run else "·"
    return f"{mark} {ticket_id}  {ws.tickets[ticket_id].subject[:60]}"


# ---------------------------------------------------------------- actions (run before the page redraws)

def pick_from_table() -> None:
    rows = st.session_state.inbox_table["selection"]["rows"]
    if rows:
        st.session_state.ticket = list(ws.tickets)[rows[0]]


def submit_pasted() -> None:
    s = st.session_state
    res = ws.add_ticket(s.new_sender, s.new_subject, s.new_body, s.new_account)
    if res["ok"]:
        ws.run(res["ticket_id"], live=s.get("new_live", False))
        s.ticket = res["ticket_id"]
    s.pasted = res


def run_live(ticket_id: str) -> None:
    ws.run(ticket_id, live=True)


def decide_preview(ticket_id: str, approve: bool) -> None:
    s = st.session_state
    picked = [s[k] for k in (f"approver0_{ticket_id}", f"approver1_{ticket_id}") if s.get(k)]
    first = picked[0] if picked else ""
    if approve:
        s.approval_result = ws.approve(ticket_id, first, picked[1] if len(picked) > 1 else None)
    else:
        s.approval_result = ws.reject(ticket_id, first)
    s.approval_for = ticket_id


# ---------------------------------------------------------------- page

ws = workspace()
if "ticket" not in st.session_state:
    st.session_state.ticket = next(iter(ws.tickets))

st.title("Northstar support pilot")
st.caption("Scratch copy of the data. Snapshot date 2026-12-01. "
           + ("A model key is set." if llm.available() else "No model key: replies use templates."))
st.sidebar.selectbox("Ticket", list(ws.tickets), format_func=label, key="ticket")
st.sidebar.markdown("\n\n".join(f"{m} {name}" for name, (m, _) in OUTCOMES.items()))
ticket_id = st.session_state.ticket
run = ws.runs[ticket_id]
ticket, d, reply = run.ticket, run.out["decision"], run.out["reply"]

inbox_tab, ticket_tab, trace_tab, eval_tab = st.tabs(["Inbox", "Ticket", "Trace", "Evals"])

with inbox_tab:
    with st.expander("Paste a new ticket and run it"):
        with st.form("new_ticket"):
            st.text_input("From (email address)", key="new_sender",
                          help="The sender's domain decides whether the message is trusted for the account.")
            st.text_input("Account id (optional, e.g. ACC-101)", key="new_account")
            st.text_input("Subject", key="new_subject")
            st.text_area("Message", key="new_body", height=160)
            st.checkbox("Use the live model (costs money)", key="new_live", disabled=not llm.available())
            st.form_submit_button("Run ticket", on_click=submit_pasted)
        pasted = st.session_state.get("pasted")
        if pasted and pasted["ok"]:
            st.success(f"{pasted['ticket_id']} was run and selected. Open the Ticket tab.")
        elif pasted:
            st.error(f"{pasted['code']}: {pasted['message']}")

    rows = []
    for tid, t in ws.tickets.items():
        r = ws.runs[tid].out["decision"]
        linked = ", ".join(e.source_file for e in t.linked_emails)
        rows.append({"ticket": tid, "outcome": f"{OUTCOMES[r['outcome']][0]} {r['outcome']}", "intent": r["intent"],
                     "from": t.sender, "subject": t.subject, "duplicates linked": linked, "origin": t.origin})
    colours = [OUTCOMES[ws.runs[t].out["decision"]["outcome"]][1] for t in ws.tickets]
    table = pd.DataFrame(rows).style.apply(
        lambda row: [f"background-color: {colours[row.name]}; color: #111"] * len(row), axis=1)
    st.caption(f"{len(rows)} tickets. A duplicate email is linked to its first ticket, not run again. "
               "Select a row to open it.")
    st.dataframe(table, hide_index=True, height=600, key="inbox_table",
                 on_select=pick_from_table, selection_mode="single-row")

with ticket_tab:
    st.subheader(f"{OUTCOMES[d['outcome']][0]} {ticket_id}: {d['outcome']}")
    left, right = st.columns(2)
    with left:
        st.markdown("**Original message** (untrusted text)")
        plain(f"From: {ticket.sender}\nSubject: {ticket.subject}\n\n{ticket.body}")
        for e in ticket.linked_emails:
            with st.expander(f"Linked duplicate: {e.source_file}"):
                plain(f"From: {e.sender}\nSubject: {e.subject}\n\n{e.body}")
        if ticket.extra_questions:
            st.markdown("**Extra questions from the duplicates**")
            plain("\n\n".join(ticket.extra_questions))
    with right:
        st.markdown("**Decision**")
        who = d["targets"] or d["contacts"]
        plain("\n".join([f"Intent:     {d['intent']}",
                         f"Outcome:    {d['outcome']}",
                         f"Verdict:    {d['verdict'] or '-'}",
                         f"Reasons:    {', '.join(d['situations']) or '-'}",
                         "Routed to:  " + (", ".join(f"{t['staff_id']} {t['full_name'] or ''} ({t['role']})" for t in who) or "-"),
                         *[f"Note:       {n}" for n in d["notes"]]]))
        st.markdown(f"**Draft reply** (worded by: {reply.get('decided_by')}; a person sends it)")
        if reply.get("ok"):
            plain(reply["text"])
        else:
            st.error(f"{reply.get('code')}: {reply.get('message')}")
        if d.get("policy_refs"):
            st.markdown("**Citations**")
            plain("\n".join(d["policy_refs"]))
        st.button("Run again with the live model", on_click=run_live, args=(ticket_id,), disabled=not llm.available(),
                  help="About $0.006. Starts again from a clean copy of the data.")

    st.markdown("**Blocked actions**")
    blocked = demo.blocked_actions(run)
    for b in blocked:
        st.error(f"{b['action']} ({b['phase']}): {', '.join(b['rule_ids'])}")
        plain("\n".join(b["messages"]))
    if not blocked:
        if d["outcome"] == "BLOCK_AND_ESCALATE":
            st.info("The case was stopped before any write was attempted, so no write reached the guard. "
                    "The reasons are listed in the decision above.")
        else:
            st.caption("None.")
    for err in run.out["act"]["errors"]:
        st.error(f"{err.get('code')}: {err.get('message')}")

    item = run.preview
    if item:
        st.markdown(f"**Preview: {item['tool']}** (nothing is written until a person approves)")
        st.dataframe(pd.DataFrame([{k: str(v) for k, v in c.items()} for c in item["preview"].get("changes", [])]),
                     hide_index=True)
        if item["status"] == "PENDING":
            for i, need in enumerate(ws.approvers(ticket_id)):
                st.selectbox(f"Approver ({need['role']})", need["staff_ids"], key=f"approver{i}_{ticket_id}")
            a, r, _ = st.columns([1, 1, 6])
            a.button("Approve", type="primary", on_click=decide_preview, args=(ticket_id, True))
            r.button("Reject", on_click=decide_preview, args=(ticket_id, False))
        elif item["status"] == "COMMITTED":
            st.success(f"Committed: action {item['action_id']}, approved by {item['approver_id']}.")
        else:
            st.warning(f"Rejected by {item['approver_id']}. Nothing was written.")
        result = st.session_state.get("approval_result")
        if result and st.session_state.get("approval_for") == ticket_id and not result["ok"]:
            st.error(f"{result['code']}: {result['message']}")

with trace_tab:
    trace = run.trace()
    labels = trace["labels"]
    st.caption(f"{ticket_id}: {len(trace['spans'])} spans, cost ${labels.get('total_cost_usd') or 0:.5f}, "
               f"models: {', '.join(labels.get('model_ids') or []) or 'none'}. Personal data is masked.")
    for depth, s in demo.spans_in_order(trace):
        indent = " " * depth
        flag = {"blocked": "🔴 BLOCKED  ", "error": "⚠️ ERROR  "}.get(s["status"], "")
        with st.expander(f"{indent}{flag}{s['name']}  ({s.get('ms', 0)} ms)"):
            if s["status"] == "blocked" and s["name"].startswith("guard "):
                st.error(", ".join(s["outputs"].get("guard.rule_ids") or []) or "blocked")
            st.json({"status": s["status"], "inputs": s["inputs"], "outputs": s["outputs"]})

with eval_tab:
    live = st.checkbox("Use the live model for the re-run (about $0.24)", disabled=not llm.available())
    if st.button("Re-run eval"):
        with st.spinner("Running the evaluation…"):
            st.session_state.rerun = demo.rerun_eval(ws.root / "eval", live=live)
    rerun = st.session_state.get("rerun")
    if rerun:
        if rerun["ok"]:
            if rerun["illegal_writes_found"]:
                st.error("The re-run found illegal writes.")
            st.info("Re-run for this session. The committed results below are unchanged.")
            markdown(rerun["markdown"])
            st.divider()
        else:
            st.error(f"{rerun['code']}: {rerun['message']}")
    if demo.RESULTS_MD.exists():
        st.caption("Committed results: eval/results.md")
        markdown(results_text(str(demo.RESULTS_MD), demo.RESULTS_MD.stat().st_mtime))
    else:
        st.warning("eval/results.md does not exist yet. Run: python eval/run_eval.py")
