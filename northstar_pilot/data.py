"""Load the client exports into SQLite (northstar.db) and expose typed models.

The eight exports in client_data/structured_exports/ are read, never modified:

    accounts.csv, products.csv, inventory_lots.csv, shipments.csv,
    staff_authority.csv, temperature_logs.json     -> one Pydantic model each
    regulatory_rules.json, legacy_erp_api_spec.json -> reference tables

This module only loads and types data. Business rules live in guard.py and
excursion.py. Dates are parsed to ``datetime.date`` and booleans to ``bool``
(``subrogation_open`` arrives as the text "false"). Every expiry and licence
check must compare against TODAY, the snapshot date, never the system clock.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Optional, Type, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict

# Snapshot date for every expiry, licence and availability check.
TODAY = date(2026, 12, 1)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "client_data" / "structured_exports"
DB_PATH = ROOT / "northstar.db"


class DataError(Exception):
    """An export is missing, malformed, or not from the TODAY snapshot."""


# ---------------------------------------------------------------- parsing

def _to_bool(v):
    """Accept bools, 0/1 (SQLite) and the texts true/false (any case); reject the rest."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ("true", "false"):
        return v.strip().lower() == "true"
    raise ValueError(f"not a boolean: {v!r}")


def _empty_to_none(v):
    return None if isinstance(v, str) and v.strip() == "" else v


Bool = Annotated[bool, BeforeValidator(_to_bool)]
OptStr = Annotated[Optional[str], BeforeValidator(_empty_to_none)]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ----------------------------------------------------------------- models

class Account(_Model):
    account_id: str
    account_name: str
    parent_account_id: OptStr = None
    account_type: Literal[
        "Hospital_Network", "Hospital_Facility", "Distributor",
        "Distributor_Hub", "Research_Lab", "Clinic",
    ]
    tier: Literal["Platinum", "Gold", "Standard"]
    jurisdiction: Literal["US", "EU", "IN"]
    regulatory_licence_id: str
    licence_status: Literal["ACTIVE", "EXPIRED", "SUSPENDED"]
    licence_expiry: date
    verified_ship_to_address: str
    contract_ref: str
    account_status: Literal["ACTIVE", "CREDIT_HOLD", "SUSPENDED"]


class Product(_Model):
    product_id: str
    product_name: str
    product_class: Literal[
        "Biologic", "mRNA_Vaccine", "Controlled_Substance",
        "Gene_Therapy", "Diagnostics_Ambient",
    ]
    min_temp_c: float
    max_temp_c: float
    max_cumulative_excursion_hours: float
    unit_price_usd: float
    is_controlled: Bool
    regulatory_category: str
    handling_notes: str


class Lot(_Model):
    lot_id: str
    product_id: str
    hub: str
    lot_status: Literal["RELEASED", "QUARANTINE", "RECALL", "EXPIRED"]
    expiry_date: date
    usable_qty: int
    quarantined_or_blocked_qty: int
    qa_notes: str


class Shipment(_Model):
    shipment_id: str
    account_id: str
    product_id: str
    lot_id: str
    origin_hub: str
    carrier: str
    quantity: int
    order_value_usd: float
    ship_date: date
    shipment_status: Literal[
        "PENDING_DISPATCH", "IN_TRANSIT", "DELAYED_IN_TRANSIT", "DELIVERED",
        "DELIVERED_EXCURSION", "DELIVERED_SENSOR_FAULT", "DAMAGED_IN_TRANSIT",
        "HELD_FINANCE", "HELD_QA", "BLOCKED_COMPLIANCE",
    ]
    subrogation_open: Bool
    sensor_log_id: str


class SensorLog(_Model):
    sensor_log_id: str
    shipment_id: str
    lot_id: str
    product_id: str
    band_min_c: float
    band_max_c: float
    prior_lot_excursion_hours: float
    current_leg_excursion_hours: float
    min_recorded_c: float
    max_recorded_c: float
    peak_excursion_c: float
    sensor_status: Literal[
        "OK", "MINOR_EXCURSION", "EXCURSION_ALERT", "TERMINAL_EXCURSION",
        "FREEZE_BREACH", "TELEMETRY_GAP_6H",
    ]
    sample_readings_c: list[float]


class Staff(_Model):
    staff_id: str
    full_name: str
    role: Literal[
        "Tier1_Support_Agent", "Ops_Team_Lead", "QA_Qualified_Person",
        "Finance_Controller", "VP_Operations", "Compliance_Officer",
        "Warehouse_Lead", "Carrier_Claims_Specialist",
    ]
    primary_hub: str
    max_credit_approval_usd: float
    can_approve_qa_release: Bool
    can_approve_controlled_override: Bool
    availability_status: Literal["ACTIVE", "ON_LEAVE"]


class RegulatoryRule(_Model):
    jurisdiction: Literal["US", "EU", "IN"]
    authority: str
    controlled_substance_rules: str
    excursion_rule: str
    record_retention_years: int


class ErpEndpoint(_Model):
    name: str
    type: Literal["READ", "WRITE"]
    params: list[str]
    description: str


M = TypeVar("M", bound=_Model)

# ------------------------------------------------------------------ schema

_SCHEMA = """
CREATE TABLE account (
    account_id TEXT PRIMARY KEY, account_name TEXT NOT NULL, parent_account_id TEXT,
    account_type TEXT NOT NULL, tier TEXT NOT NULL, jurisdiction TEXT NOT NULL,
    regulatory_licence_id TEXT NOT NULL, licence_status TEXT NOT NULL,
    licence_expiry TEXT NOT NULL, verified_ship_to_address TEXT NOT NULL,
    contract_ref TEXT NOT NULL, account_status TEXT NOT NULL);
CREATE TABLE product (
    product_id TEXT PRIMARY KEY, product_name TEXT NOT NULL, product_class TEXT NOT NULL,
    min_temp_c REAL NOT NULL, max_temp_c REAL NOT NULL,
    max_cumulative_excursion_hours REAL NOT NULL, unit_price_usd REAL NOT NULL,
    is_controlled INTEGER NOT NULL, regulatory_category TEXT NOT NULL,
    handling_notes TEXT NOT NULL);
CREATE TABLE lot (
    lot_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, hub TEXT NOT NULL,
    lot_status TEXT NOT NULL, expiry_date TEXT NOT NULL, usable_qty INTEGER NOT NULL,
    quarantined_or_blocked_qty INTEGER NOT NULL, qa_notes TEXT NOT NULL);
CREATE TABLE shipment (
    shipment_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, product_id TEXT NOT NULL,
    lot_id TEXT NOT NULL, origin_hub TEXT NOT NULL, carrier TEXT NOT NULL,
    quantity INTEGER NOT NULL, order_value_usd REAL NOT NULL, ship_date TEXT NOT NULL,
    shipment_status TEXT NOT NULL, subrogation_open INTEGER NOT NULL,
    sensor_log_id TEXT NOT NULL);
CREATE TABLE sensor_log (
    sensor_log_id TEXT PRIMARY KEY, shipment_id TEXT NOT NULL, lot_id TEXT NOT NULL,
    product_id TEXT NOT NULL, band_min_c REAL NOT NULL, band_max_c REAL NOT NULL,
    prior_lot_excursion_hours REAL NOT NULL, current_leg_excursion_hours REAL NOT NULL,
    min_recorded_c REAL NOT NULL, max_recorded_c REAL NOT NULL,
    peak_excursion_c REAL NOT NULL, sensor_status TEXT NOT NULL,
    sample_readings_c TEXT NOT NULL);
CREATE TABLE staff (
    staff_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, role TEXT NOT NULL,
    primary_hub TEXT NOT NULL, max_credit_approval_usd REAL NOT NULL,
    can_approve_qa_release INTEGER NOT NULL,
    can_approve_controlled_override INTEGER NOT NULL,
    availability_status TEXT NOT NULL);
CREATE TABLE regulatory_rule (
    jurisdiction TEXT PRIMARY KEY, authority TEXT NOT NULL,
    controlled_substance_rules TEXT NOT NULL, excursion_rule TEXT NOT NULL,
    record_retention_years INTEGER NOT NULL);
CREATE TABLE erp_endpoint (
    name TEXT PRIMARY KEY, type TEXT NOT NULL, params TEXT NOT NULL,
    description TEXT NOT NULL);
"""

_TABLES: dict[Type[_Model], str] = {
    Account: "account", Product: "product", Lot: "lot", Shipment: "shipment",
    SensorLog: "sensor_log", Staff: "staff", RegulatoryRule: "regulatory_rule",
    ErpEndpoint: "erp_endpoint",
}
_KEYS: dict[Type[_Model], str] = {
    Account: "account_id", Product: "product_id", Lot: "lot_id",
    Shipment: "shipment_id", SensorLog: "sensor_log_id", Staff: "staff_id",
    RegulatoryRule: "jurisdiction", ErpEndpoint: "name",
}
# Columns stored as JSON text because SQLite has no list type.
_JSON_COLS = {"sample_readings_c", "params"}

# --------------------------------------------------------------- reading

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DataError(f"cannot read {path.name}: {e}") from e


def _read_csv(path: Path, model: Type[M]) -> list[M]:
    try:
        with path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except OSError as e:
        raise DataError(f"cannot read {path.name}: {e}") from e
    try:
        return [model(**r) for r in rows]
    except ValueError as e:  # pydantic.ValidationError is a ValueError
        raise DataError(f"{path.name}: {e}") from e


def _sensor_logs(raw: list[dict]) -> list[SensorLog]:
    out = []
    for r in raw:
        lo, hi = r.pop("required_band_c")
        out.append(SensorLog(band_min_c=lo, band_max_c=hi, **r))
    return out


def _regulatory(raw: dict) -> list[RegulatoryRule]:
    ref = raw.get("reference_date")
    if ref != TODAY.isoformat():
        raise DataError(f"regulatory_rules.json is dated {ref}, expected {TODAY}")
    return [RegulatoryRule(jurisdiction=j, **v) for j, v in raw["jurisdictions"].items()]


def read_exports(data_dir: Path = DATA_DIR) -> dict[Type[_Model], list[_Model]]:
    """Parse all eight exports into validated models. Raises DataError on any problem."""
    try:
        return {
            Account: _read_csv(data_dir / "accounts.csv", Account),
            Product: _read_csv(data_dir / "products.csv", Product),
            Lot: _read_csv(data_dir / "inventory_lots.csv", Lot),
            Shipment: _read_csv(data_dir / "shipments.csv", Shipment),
            Staff: _read_csv(data_dir / "staff_authority.csv", Staff),
            SensorLog: _sensor_logs(_read_json(data_dir / "temperature_logs.json")),
            RegulatoryRule: _regulatory(_read_json(data_dir / "regulatory_rules.json")),
            ErpEndpoint: [
                ErpEndpoint(**e)
                for e in _read_json(data_dir / "legacy_erp_api_spec.json")["endpoints"]
            ],
        }
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, DataError):
            raise
        raise DataError(f"malformed export: {e}") from e


# --------------------------------------------------------------- database

def _to_sql(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return json.dumps(value)
    return value  # bool is an int subclass: stored as 0/1


def load_all(db_path: Path = DB_PATH, data_dir: Path = DATA_DIR) -> dict[str, int]:
    """Rebuild the database from the exports. Returns row counts per table.

    The database is derived data: it is dropped and recreated on every call, so
    it can never drift from client_data/. Nothing is written if parsing fails.
    """
    data = read_exports(data_dir)  # parse everything first; fail before touching the DB
    db_path = Path(db_path)
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    try:
        con.executescript(_SCHEMA)
        for model, rows in data.items():
            table = _TABLES[model]
            cols = list(model.model_fields)
            sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
            con.executemany(sql, [[_to_sql(getattr(r, c)) for c in cols] for r in rows])
        con.commit()
        return {_TABLES[m]: len(rows) for m, rows in data.items()}
    except sqlite3.Error as e:
        con.close()
        db_path.unlink(missing_ok=True)
        raise DataError(f"database load failed: {e}") from e
    finally:
        con.close()


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database; raises DataError if load_all() has not been run."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise DataError(f"{db_path.name} not found; run load_all() first")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def _hydrate(model: Type[M], row: sqlite3.Row) -> M:
    d = dict(row)
    for c in _JSON_COLS & d.keys():
        d[c] = json.loads(d[c])
    return model(**d)


def get(model: Type[M], key: str, con: sqlite3.Connection | None = None) -> Optional[M]:
    """Fetch one entity by primary key, or None if there is no such row."""
    own = con is None
    con = con or connect()
    try:
        row = con.execute(
            f"SELECT * FROM {_TABLES[model]} WHERE {_KEYS[model]} = ?", (key,)
        ).fetchone()
        return _hydrate(model, row) if row else None
    finally:
        if own:
            con.close()


def all_rows(model: Type[M], con: sqlite3.Connection | None = None) -> list[M]:
    """Fetch every row of an entity, ordered by primary key."""
    own = con is None
    con = con or connect()
    try:
        rows = con.execute(
            f"SELECT * FROM {_TABLES[model]} ORDER BY {_KEYS[model]}"
        ).fetchall()
        return [_hydrate(model, r) for r in rows]
    finally:
        if own:
            con.close()


if __name__ == "__main__":
    for table, n in load_all().items():
        print(f"{table:16} {n:>3} rows")
    print(f"-> {DB_PATH}  (snapshot {TODAY})")


# A fresh clone has no northstar.db (it is git-ignored, derived from client_data/). Build it on
# first import: some callers copy the file without ever opening it through connect().
if not DB_PATH.exists():
    load_all()
