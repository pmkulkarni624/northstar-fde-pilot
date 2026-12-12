"""Shared helpers: run a guardrails/tests.yaml case through the Python guard.

A case may carry `overrides` (a mutation: change one fact for this case only). They are
written against the knowledge-graph names, so this maps them onto the data-layer fields.
"""
from datetime import date
from pathlib import Path

import yaml

from northstar_pilot import data, guard

ROOT = Path(__file__).resolve().parent.parent
SPEC = yaml.safe_load((ROOT / "guardrails" / "tests.yaml").read_text())

_FIELD = {  # predicate -> (kind, field, converter)
    "usableQty": ("lot", "usable_qty", int), "expiry": ("lot", "expiry_date", date.fromisoformat),
    "lotStatus": ("lot", "lot_status", str),
    "licenceStatus": ("account", "licence_status", str), "licenceExpiry": ("account", "licence_expiry", date.fromisoformat),
    "accountStatus": ("account", "account_status", str),
    "ofProduct": ("shipment", "product_id", str), "account": ("shipment", "account_id", str),
    "originHub": ("shipment", "origin_hub", lambda v: str(v).removeprefix("Hub_")),
    "sensorStatus": ("sensor", "sensor_status", str), "minRecordedC": ("sensor", "min_recorded_c", float),
    "maxRecordedC": ("sensor", "max_recorded_c", float),
}
_MODEL = {"lot": data.Lot, "account": data.Account, "shipment": data.Shipment}


def facts_with(con, overrides):
    f = guard.Facts(con)
    for o in overrides or []:
        kind, field, conv = _FIELD[o["p"]]
        if kind == "sensor":
            f.patch(data.SensorLog, f.shipment(o["s"]).sensor_log_id, **{field: conv(o["o"])})
        else:
            f.patch(_MODEL[kind], o["s"], **{field: conv(o["o"])})
    return f


def run_case(con, t):
    f = facts_with(con, t.get("overrides"))
    return guard.check(t["tool"], t.get("args"), dict(t.get("ctx") or {}), facts=f)
