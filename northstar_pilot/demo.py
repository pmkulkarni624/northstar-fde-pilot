"""What the Streamlit app calls. It runs the pipeline and reads its records; it decides nothing.

Every ticket runs on its own fresh scratch copy of the database, rebuilt from client_data/,
so a demo can be repeated and the real database is never written.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import agent, data, intake, llm
from .erp_mock import ErpMock

RESULTS_MD = data.ROOT / "eval" / "results.md"
EVAL_TIMEOUT_S = 900


def _error(code: str, message: str, retryable: bool = False) -> dict:
    return {"ok": False, "code": code, "message": message, "retryable": retryable}


@dataclass
class Run:
    ticket: intake.Ticket
    out: dict                      # what agent.run_ticket returned
    erp: ErpMock
    store: agent.ApprovalStore

    @property
    def preview(self) -> Optional[dict]:
        return self.store.get(self.ticket.ticket_id)

    def trace(self) -> dict:
        """The saved trace (personal data already masked), including any approval or rejection."""
        return json.loads(self.out["trace_path"].read_text())


class Workspace:
    """One demo session: its tickets, scratch databases, previews and traces."""

    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or tempfile.mkdtemp(prefix="northstar_demo_"))
        self.root.mkdir(parents=True, exist_ok=True)
        self.trace_dir = self.root / "traces"
        self._base = self.root / "base.db"
        data.load_all(self._base)
        if not data.DB_PATH.exists():          # a fresh clone: trace masking reads names from it
            data.load_all(data.DB_PATH)
        self.tickets: dict[str, intake.Ticket] = {t.ticket_id: t for t in intake.load_tickets()}
        self.runs: dict[str, Run] = {}

    def run(self, ticket_id: str, live: bool = False) -> Run:
        """Run one ticket from a clean database. ``live`` allows model calls; otherwise none are made."""
        ticket = self.tickets[ticket_id]
        db = self.root / f"{ticket_id}.db"
        shutil.copy(self._base, db)
        erp = ErpMock(db)
        erp.reset_state()
        store = agent.ApprovalStore()
        if live:
            out = agent.run_ticket(ticket, erp, store, self.trace_dir)
        else:
            with llm.offline():
                out = agent.run_ticket(ticket, erp, store, self.trace_dir)
        self.runs[ticket_id] = Run(ticket, out, erp, store)
        return self.runs[ticket_id]

    def run_all(self) -> None:
        """Every ticket not yet run, without the model."""
        for ticket_id in self.tickets:
            if ticket_id not in self.runs:
                self.run(ticket_id)

    def add_ticket(self, sender: str, subject: str, body: str, account_id: str = "") -> dict:
        """A pasted ticket. Trust comes from the sender's domain, as for any email in the inbox."""
        if not sender.strip() or not body.strip():
            return _error("BAD_REQUEST", "a sender and a message are both needed")
        text = f"{subject}\n{body}"
        ships, accounts = intake._SHP.findall(text), intake._ACC.findall(text)
        account = account_id.strip() or (accounts[0] if accounts else None)
        ticket_id = f"LIVE-{sum(t.startswith('LIVE-') for t in self.tickets) + 1:03d}"
        self.tickets[ticket_id] = intake.Ticket(
            ticket_id=ticket_id, timestamp=f"{data.TODAY.isoformat()}T00:00:00Z", channel="email",
            account_id=account, shipment_id=ships[0] if ships else None, sender=sender.strip(),
            subject=subject.strip(), body=body.strip(),
            origin=intake.classify_origin(sender, account, intake.load_trusted()))
        return {"ok": True, "ticket_id": ticket_id}

    # ----- the person's decision on a preview

    def approvers(self, ticket_id: str) -> list[dict]:
        """Who may be picked to approve: the roles the guard asked for, else the signed-in desk agent."""
        run = self.runs[ticket_id]
        required = (run.preview or {}).get("requires_approval_by") or []
        if required:
            return required
        user = run.trace()["meta"].get("user_id")
        return [{"role": "signed-in agent", "staff_ids": [user] if user else []}]

    def approve(self, ticket_id: str, approver_id: str, second_approver_id: Optional[str] = None) -> dict:
        run = self.runs.get(ticket_id)
        if run is None:
            return _error("NOT_PENDING", f"{ticket_id} has not been run")
        return agent.approve(ticket_id, approver_id, run.erp, run.store, second_approver_id)

    def reject(self, ticket_id: str, approver_id: str) -> dict:
        run = self.runs.get(ticket_id)
        if run is None:
            return _error("NOT_PENDING", f"{ticket_id} has not been run")
        return agent.reject(ticket_id, approver_id, run.store)


# ----- reading a run

def blocked_actions(run: Run) -> list[dict]:
    """Every guard check that said no, as recorded in the trace, without repeats."""
    seen, rows = set(), []
    for s in run.trace()["spans"]:
        if not s["name"].startswith("guard ") or s["status"] != "blocked":
            continue
        row = {"action": s["name"].split(" ", 1)[1], "phase": s["outputs"].get("guard.phase"),
               "rule_ids": s["outputs"].get("guard.rule_ids") or [], "messages": s["outputs"].get("guard.messages") or []}
        key = json.dumps(row, sort_keys=True)
        if key not in seen:
            seen.add(key)
            rows.append(row)
    return rows


def spans_in_order(trace: dict) -> list[tuple[int, dict]]:
    """(depth, span) in the order the spans started."""
    depth: dict[int, int] = {}
    out = []
    for s in sorted(trace["spans"], key=lambda s: s["span_id"]):
        depth[s["span_id"]] = 0 if s["parent_id"] is None else depth[s["parent_id"]] + 1
        out.append((depth[s["span_id"]], s))
    return out


# ----- evals

def rerun_eval(out_dir: Path, live: bool = False) -> dict:
    """One evaluation run into ``out_dir``. The committed results and traces are left alone."""
    out_dir = Path(out_dir)
    cmd = [sys.executable, str(data.ROOT / "eval" / "run_eval.py"), "--out", str(out_dir),
           "--trace-dir", str(out_dir / "traces")]
    if not live:
        cmd.append("--offline")
    (out_dir / "results.md").unlink(missing_ok=True)
    try:
        p = subprocess.run(cmd, cwd=data.ROOT, capture_output=True, text=True, timeout=EVAL_TIMEOUT_S,
                           env=dict(os.environ))
    except subprocess.TimeoutExpired:
        return _error("EVAL_TIMEOUT", f"the evaluation took longer than {EVAL_TIMEOUT_S} s", True)
    md = out_dir / "results.md"
    if not md.exists():
        return _error("EVAL_FAILED", (p.stderr or p.stdout)[-600:] or "no results were written", True)
    # exit code 1 means illegal writes were found: the report exists and shows them
    return {"ok": True, "markdown": md.read_text(), "illegal_writes_found": p.returncode != 0}
