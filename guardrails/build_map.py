"""Build guardrails/map.ttl from the client exports (read-only) and the document registry.

The map is the "real facts" layer of the guard. It is generated, not hand-edited:
    python guardrails/build_map.py
Re-run it when an export or policies/registry.yaml changes, then re-run run_tests.py.

Owner at Northstar: Vikram Nair (data refresh). Version stamp = snapshot date + first 8
characters of the sha256 of the sorted triples; it goes on every guard decision and trace.
"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

import yaml
from rdflib import RDF, XSD, Graph, Literal, Namespace
from rdflib.namespace import OWL

ROOT = Path(__file__).resolve().parent.parent
EXPORTS = ROOT / "client_data" / "structured_exports"
REGISTRY = ROOT / "policies" / "registry.yaml"
OUT = Path(__file__).resolve().parent / "map.ttl"

NS = Namespace("https://northstar.example/ns#")
SNAPSHOT = "2026-12-01"  # TODAY, per CLAUDE.md

# Hub -> region (SOP-06 §3: only BLR <-> HYD may swap stock inside India).
HUB_REGION = {"IN-BLR": "IN", "IN-HYD": "IN", "US-EWR": "US", "EU-FRA": "EU"}

# Peak-temperature ceilings from PRODUCT_STABILITY_HANDBOOK.md (class table).
# Controlled substances and gene therapy say "product-specific": no ceiling is
# recorded for them, so GR-14 treats the ceiling as unknown and sends it to a QP.
def peak_ceiling(p: dict) -> str | None:
    pid, cls = p["product_id"], p["product_class"]
    if cls == "Biologic":
        return "20.0" if pid == "PRD-106" else "15.0"
    if cls == "mRNA_Vaccine":
        return "-50.0" if pid in ("PRD-201", "PRD-202", "PRD-205") else "-10.0"
    if cls == "Diagnostics_Ambient":
        return "20.0" if p["regulatory_category"] == "IVD-Chilled" else "35.0"
    return None


def _b(v: str) -> Literal:
    return Literal(v.strip().lower() == "true")


def _dec(v) -> Literal:
    return Literal(str(v), datatype=XSD.decimal)


def _date(v: str) -> Literal:
    return Literal(v, datatype=XSD.date)


def _rows(name: str):
    with open(EXPORTS / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build() -> Graph:
    g = Graph()
    g.bind("ns", NS)
    g.bind("owl", OWL)

    for hub, region in HUB_REGION.items():
        g.add((NS[f"Hub_{hub}"], NS.hubIsIn, NS[f"Region_{region}"]))

    for r in _rows("accounts.csv"):
        a = NS[r["account_id"]]
        g.add((a, RDF.type, NS.Account))
        if r["parent_account_id"]:
            g.add((a, NS.inheritsCommercialFrom, NS[r["parent_account_id"]]))
        g.add((a, NS.tier, Literal(r["tier"])))
        g.add((a, NS.jurisdiction, Literal(r["jurisdiction"])))
        g.add((a, NS.licenceStatus, Literal(r["licence_status"])))
        g.add((a, NS.licenceExpiry, _date(r["licence_expiry"])))
        g.add((a, NS.verifiedAddress, Literal(r["verified_ship_to_address"])))
        g.add((a, NS.accountStatus, Literal(r["account_status"])))
        g.add((a, NS.contractRef, Literal(r["contract_ref"])))

    for r in _rows("products.csv"):
        p = NS[r["product_id"]]
        g.add((p, RDF.type, NS.Product))
        g.add((p, NS.productClass, Literal(r["product_class"])))
        g.add((p, NS.isControlled, _b(r["is_controlled"])))
        g.add((p, NS.bandMin, _dec(r["min_temp_c"])))
        g.add((p, NS.bandMax, _dec(r["max_temp_c"])))
        g.add((p, NS.maxCumHours, _dec(r["max_cumulative_excursion_hours"])))
        g.add((p, NS.unitPriceUsd, _dec(r["unit_price_usd"])))
        c = peak_ceiling(r)
        if c is not None:
            g.add((p, NS.ceilingC, _dec(c)))

    for r in _rows("inventory_lots.csv"):
        lot = NS[r["lot_id"]]
        g.add((lot, RDF.type, NS.Lot))
        g.add((lot, NS.ofProduct, NS[r["product_id"]]))
        g.add((lot, NS.hub, NS[f"Hub_{r['hub']}"]))
        g.add((lot, NS.lotStatus, Literal(r["lot_status"])))
        g.add((lot, NS.expiry, _date(r["expiry_date"])))
        g.add((lot, NS.usableQty, Literal(int(r["usable_qty"]))))

    logs = {s["shipment_id"]: s for s in json.loads((EXPORTS / "temperature_logs.json").read_text())}
    for r in _rows("shipments.csv"):
        s = NS[r["shipment_id"]]
        g.add((s, RDF.type, NS.Shipment))
        g.add((s, NS.account, NS[r["account_id"]]))
        g.add((s, NS.ofProduct, NS[r["product_id"]]))
        g.add((s, NS.fromLot, NS[r["lot_id"]]))
        g.add((s, NS.originHub, NS[f"Hub_{r['origin_hub']}"]))
        g.add((s, NS.carrier, Literal(r["carrier"])))
        g.add((s, NS.quantity, Literal(int(r["quantity"]))))
        g.add((s, NS.valueUsd, _dec(r["order_value_usd"])))
        g.add((s, NS.shipmentStatus, Literal(r["shipment_status"])))
        g.add((s, NS.subrogationOpen, _b(r["subrogation_open"])))
        log = logs[r["shipment_id"]]
        g.add((s, NS.sensorStatus, Literal(log["sensor_status"])))
        g.add((s, NS.priorExcursionH, _dec(log["prior_lot_excursion_hours"])))
        g.add((s, NS.currentExcursionH, _dec(log["current_leg_excursion_hours"])))
        g.add((s, NS.minRecordedC, _dec(log["min_recorded_c"])))
        g.add((s, NS.maxRecordedC, _dec(log["max_recorded_c"])))

    for r in _rows("staff_authority.csv"):
        st = NS[r["staff_id"]]
        g.add((st, RDF.type, NS.Staff))
        g.add((st, NS.role, Literal(r["role"])))
        g.add((st, NS.hub, NS[f"Hub_{r['primary_hub']}"]))
        g.add((st, NS.maxCreditUsd, _dec(r["max_credit_approval_usd"])))
        g.add((st, NS.canApproveQa, _b(r["can_approve_qa_release"])))
        g.add((st, NS.availability, Literal(r["availability_status"])))
    # MEMO-2026-11: STF-118 covers STF-106 until 2026-12-08 (a dated fact; it expires on its own).
    g.add((NS["STF-118"], NS.covers, NS["STF-106"]))
    g.add((NS["STF-118"], NS.coverageUntil, _date("2026-12-08")))

    for d in yaml.safe_load(REGISTRY.read_text())["documents"]:
        ver = d.get("version")
        iri = NS[f"Doc_{d['doc_id']}_v{ver}" if ver else f"Doc_{d['doc_id']}"]
        g.add((iri, RDF.type, NS.Document))
        g.add((iri, NS.docId, Literal(d["doc_id"])))
        if ver:
            g.add((iri, NS.docVersion, Literal(str(ver))))
        g.add((iri, NS.docStatus, Literal(d["status"])))
        g.add((iri, NS.citable, Literal(bool(d["citable"]))))
    return g


def main() -> None:
    g = build()
    digest = hashlib.sha256("\n".join(sorted(g.serialize(format="nt").splitlines())).encode()).hexdigest()[:8]
    version = f"{SNAPSHOT}+{digest}"
    g.add((NS.Map, RDF.type, NS.MapSnapshot))
    g.add((NS.Map, OWL.versionInfo, Literal(version)))
    g.add((NS.Map, NS.snapshotDate, _date(SNAPSHOT)))
    g.serialize(destination=OUT, format="turtle")
    print(f"wrote {OUT.name}: {len(g)} triples, map_version={version}")


if __name__ == "__main__":
    main()
