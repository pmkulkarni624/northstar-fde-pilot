"""Per-ticket JSON trace of inputs, decisions, guard checks and actions.

    tr = Trace("TKT-2026-1009")
    with tr.span("classify", intent="x") as s:
        ...
        s["decided_by"] = "rules"
    path = tr.save()

Each span records name, start, duration, its inputs, anything the code adds to the
span dict, and the error if the block raised (the error is re-raised, never hidden).
Nothing here makes a decision. Ticket text is stored as data only.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .data import ROOT

TRACE_DIR = ROOT / "traces"


def _jsonable(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return v.model_dump(mode="json")
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


class Trace:
    def __init__(self, ticket_id: str, directory: Optional[Path] = None):
        self.ticket_id = ticket_id
        self.directory = Path(directory or os.environ.get("NORTHSTAR_TRACE_DIR") or TRACE_DIR)
        self.started = datetime.now(timezone.utc).isoformat()
        self.spans: list[dict] = []
        self.meta: dict = {}

    @contextlib.contextmanager
    def span(self, name: str, **inputs):
        rec: dict = {"name": name, "inputs": _jsonable(inputs)}
        t0 = time.perf_counter()
        self.spans.append(rec)
        try:
            yield rec
        except Exception as e:
            rec["error"] = {"type": type(e).__name__, "message": str(e)}
            raise
        finally:
            rec["ms"] = round((time.perf_counter() - t0) * 1000, 2)
            for k in list(rec):
                rec[k] = _jsonable(rec[k])

    def to_dict(self) -> dict:
        return {"ticket_id": self.ticket_id, "started": self.started, "meta": _jsonable(self.meta),
                "spans": _jsonable(self.spans)}

    def save(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{self.ticket_id}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True))
        return path
