"""Cumulative temperature-excursion calculator (plain code, no model).

Verdicts follow docs/harness_design.md R3 (the design doc wins over the guide where they
differ). The best verdict is WITHIN_BUDGET_PENDING_QA: the system never says "safe to
administer"; a Qualified Person or approved wording does (SOP-01 §2.3).

    verdict                     guide name    meaning
    QA_QUARANTINE               UNVERIFIED    telemetry gap; QA quarantine hold (SOP-01 §2.4)
    QP_REQUIRED                 QP_REQUIRED   a Qualified Person decides; never automated
    TERMINAL                    TERMINAL      over budget, over peak ceiling, or frozen
    WITHIN_BUDGET_PENDING_QA    WITHIN_BUDGET inside every limit; wording still needs QA approval

Order of checks (Phase 5, Step 5.5):
  1. telemetry gap or corrupt log -> QA_QUARANTINE
  2. gene therapy with any anomaly -> QP_REQUIRED (other reasons are still recorded)
  3. 2-8 C biologic with min_recorded_c < 0 -> TERMINAL (freeze)
  4. total hours = prior + current leg; over the product limit, or peak over its ceiling -> TERMINAL
  5. EU biologic 2-8 C with total > 4.0 h -> QP_REQUIRED (SOP-06 §2)
  6. otherwise WITHIN_BUDGET_PENDING_QA
Everything is recomputed from hours and temperatures. sensor_status is read only to detect
TELEMETRY_GAP. A ceiling that is not on record means a QP decides (open question Q12).
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any, Optional

from . import data

QA_QUARANTINE = "QA_QUARANTINE"
QP_REQUIRED = "QP_REQUIRED"
TERMINAL = "TERMINAL"
WITHIN = "WITHIN_BUDGET_PENDING_QA"
GUIDE_NAME = {QA_QUARANTINE: "UNVERIFIED", QP_REQUIRED: "QP_REQUIRED", TERMINAL: "TERMINAL", WITHIN: "WITHIN_BUDGET"}

EU_LIMIT_HOURS = 4.0  # SOP-06 §2: EU 2-8 C biologic needs the EU QP above 4.0 h

# Peak-temperature ceilings, PRODUCT_STABILITY_HANDBOOK.md "Product Class Stability Ceilings".
# Controlled substances and gene therapy say "product-specific": no ceiling on record.
_BIOLOGIC_CEILING = {"PRD-106": 20.0}          # handbook: 15 C, 20 C for PRD-106
_MRNA_CEILING = {"PRD-201": -50.0, "PRD-202": -50.0, "PRD-205": -50.0,   # handbook mRNA rows
                 "PRD-203": -10.0, "PRD-204": -10.0}


def peak_ceiling_c(product_id: str, product_class: str, regulatory_category: str = "") -> Optional[float]:
    """Handbook ceiling for a product, or None when the handbook gives none."""
    if product_class == "Biologic":
        return _BIOLOGIC_CEILING.get(product_id, 15.0)
    if product_class == "mRNA_Vaccine":
        return _MRNA_CEILING.get(product_id)
    if product_class == "Diagnostics_Ambient":
        return 20.0 if regulatory_category == "IVD-Chilled" else 35.0
    return None


def _err(code: str, message: str) -> dict:
    return {"ok": False, "code": code, "message": message, "retryable": False}


def _get(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def evaluate(sensor_log: Any, product: Any, account: Any) -> dict:
    """Return the verdict and the numbers behind it, or an error dict for unusable input."""
    status = _get(sensor_log, "sensor_status")
    if not isinstance(status, str):
        return _err("INVALID_INPUT", "sensor log has no sensor_status")
    cls = _get(product, "product_class")
    pid = _get(product, "product_id")
    jurisdiction = _get(account, "jurisdiction")
    if not (isinstance(cls, str) and isinstance(pid, str) and isinstance(jurisdiction, str)):
        return _err("INVALID_INPUT", "product class, product id and account jurisdiction are required")

    reasons: list[str] = []
    refs: list[str] = []
    # Every check is computed, whatever the verdict, so the guard can name each rule that applies.
    flags = {"gap": False, "gene_anomaly": False, "freeze": False, "over_limit": False,
             "over_ceiling": False, "ceiling_unknown": False, "eu_over_4h": False}

    def result(verdict, total, limit, peak, ceiling, freeze) -> dict:
        return {"ok": True, "verdict": verdict, "guide_verdict": GUIDE_NAME[verdict], "total_hours": total,
                "limit_hours": limit, "peak_c": peak, "ceiling_c": ceiling, "freeze": freeze,
                "flags": flags, "reasons": reasons, "rule_refs": sorted(set(refs))}

    prior, cur = _num(_get(sensor_log, "prior_lot_excursion_hours")), _num(_get(sensor_log, "current_leg_excursion_hours"))
    tmin, tmax = _num(_get(sensor_log, "min_recorded_c")), _num(_get(sensor_log, "max_recorded_c"))
    limit = _num(_get(product, "max_cumulative_excursion_hours"))
    band_min = _num(_get(product, "min_temp_c"))
    total = None if prior is None or cur is None else round(prior + cur, 6)
    ceiling = peak_ceiling_c(pid, cls, _get(product, "regulatory_category") or "")

    # 1. Telemetry gap, or a log whose numbers are missing/corrupt: unverified.
    if status.startswith("TELEMETRY_GAP"):
        flags["gap"] = True
        reasons.append(f"telemetry gap ({status}): the cold chain cannot be verified")
        refs.append("SOP-01 §2.4")
    if None in (prior, cur, tmin, tmax, limit) or prior < 0 or cur < 0 or tmin > tmax:
        flags["gap"] = True
        reasons.append("sensor log or product limits are missing or corrupt")
        refs.append("SOP-01 §2.4")
        return result(QA_QUARANTINE, total, limit, tmax, ceiling, False)

    # 2. Gene therapy: any anomaly is a QP decision; the other reasons are still recorded.
    if cls == "Gene_Therapy":
        band_max = _num(_get(product, "max_temp_c"))
        out_of_band = band_min is not None and band_max is not None and (tmin < band_min or tmax > band_max)
        if status != "OK" or total > 0 or out_of_band:
            flags["gene_anomaly"] = True
            reasons.append("gene therapy with an anomaly: a QP decides, no automated disposition")
            refs.append("SOP-01 §2.5")

    # 3. Freeze on a 2-8 C biologic is terminal, whatever the duration.
    if cls == "Biologic" and band_min == 2.0 and tmin < 0.0:
        flags["freeze"] = True
        reasons.append(f"freeze: minimum {tmin} C is below 0.0 C")
        refs.append("SOP-01 §2.2")

    # 4. Cumulative budget and peak ceiling.
    if total > limit:
        flags["over_limit"] = True
        reasons.append(f"total {total} h exceeds the {limit} h limit (prior {prior} + current {cur})")
        refs.append("SOP-01 §2.1")
    if ceiling is None:
        flags["ceiling_unknown"] = True
        reasons.append(f"no peak ceiling on record for {pid}: a QP decides (Q12)")
        refs.append("PRODUCT_STABILITY_HANDBOOK")
    elif tmax > ceiling:
        flags["over_ceiling"] = True
        reasons.append(f"peak {tmax} C exceeds the {ceiling} C ceiling")
        refs.append("PRODUCT_STABILITY_HANDBOOK")

    # 5. EU biologic 2-8 C above 4.0 h needs the EU QP even when the global limit is higher.
    if jurisdiction == "EU" and cls == "Biologic" and band_min == 2.0 and total > EU_LIMIT_HOURS:
        flags["eu_over_4h"] = True
        reasons.append(f"EU biologic total {total} h exceeds {EU_LIMIT_HOURS} h: documented QP release needed")
        refs.append("SOP-06 §2")

    # Verdict by precedence: unverified > QP (gene) > terminal > QP (ceiling unknown, EU) > within.
    freeze = flags["freeze"]
    if flags["gap"]:
        verdict = QA_QUARANTINE
    elif flags["gene_anomaly"]:
        verdict = QP_REQUIRED
    elif freeze or flags["over_limit"] or flags["over_ceiling"]:
        verdict = TERMINAL
    elif flags["ceiling_unknown"] or flags["eu_over_4h"]:
        verdict = QP_REQUIRED
    else:
        verdict = WITHIN
        reasons.append("inside the cumulative limit and the peak ceiling; wording still needs QA approval")
        refs.append("SOP-01 §2.3")
    return result(verdict, total, limit, tmax, ceiling, freeze)


def evaluate_shipment(shipment_id: str, con=None) -> dict:
    """Look up a shipment's sensor log, product and account, then evaluate."""
    own = con is None
    try:
        con = con or data.connect()
        s = data.get(data.Shipment, shipment_id, con)
        if s is None:
            return _err("NOT_FOUND", f"shipment {shipment_id} not found")
        log = data.get(data.SensorLog, s.sensor_log_id, con)
        product = data.get(data.Product, s.product_id, con)
        account = data.get(data.Account, s.account_id, con)
        if not (log and product and account):
            return _err("NOT_FOUND", f"sensor log, product or account missing for {shipment_id}")
        return evaluate(log, product, account)
    except (data.DataError, sqlite3.Error) as e:
        return {"ok": False, "code": "DATA_UNAVAILABLE", "message": str(e), "retryable": True}
    finally:
        if own and con is not None:
            con.close()
