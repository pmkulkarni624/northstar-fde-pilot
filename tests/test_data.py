"""Tests for northstar_pilot.data: loading, typing and the TODAY snapshot constant."""
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from northstar_pilot import data
from northstar_pilot.data import (
    Account, DataError, Lot, Product, SensorLog, Shipment, Staff, TODAY,
)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "northstar.db"
    counts = data.load_all(path)
    return path, counts


def test_today_is_the_snapshot_date():
    assert TODAY == date(2026, 12, 1)


def test_module_never_reads_the_system_clock():
    src = Path(data.__file__).read_text(encoding="utf-8")
    assert not re.search(r"date\.today|datetime\.now|datetime\.today|time\.time", src)


def test_row_counts(db):
    _, counts = db
    assert counts == {
        "account": 35, "product": 28, "lot": 48, "shipment": 60,
        "sensor_log": 60, "staff": 18, "regulatory_rule": 3, "erp_endpoint": 8,
    }


def test_subrogation_text_becomes_bool(db):
    path, _ = db
    con = data.connect(path)
    by_id = {s.shipment_id: s for s in data.all_rows(Shipment, con)}
    assert all(type(s.subrogation_open) is bool for s in by_id.values())
    assert by_id["SHP-9001"].subrogation_open is False
    assert by_id["SHP-9004"].subrogation_open is True  # TKT-1004: claim is open


def test_dates_are_dates(db):
    path, _ = db
    con = data.connect(path)
    acc = data.get(Account, "ACC-009", con)  # DEA licence expired 2026-11-18
    assert acc.licence_expiry == date(2026, 11, 18) and acc.licence_status == "EXPIRED"
    assert acc.licence_expiry < TODAY
    lot = data.get(Lot, "LOT-NB-4419", con)
    assert isinstance(lot.expiry_date, date) and lot.lot_status == "RECALL"
    assert isinstance(data.get(Shipment, "SHP-9001", con).ship_date, date)


def test_booleans_and_empty_parent(db):
    path, _ = db
    con = data.connect(path)
    assert data.get(Staff, "STF-108", con).can_approve_qa_release is True
    assert data.get(Staff, "STF-106", con).availability_status == "ON_LEAVE"
    assert data.get(Product, "PRD-101", con).is_controlled is False
    assert data.get(Account, "ACC-001", con).parent_account_id is None
    assert data.get(Account, "ACC-011", con).parent_account_id == "ACC-001"


def test_sensor_log_band_and_readings(db):
    path, _ = db
    log = data.get(SensorLog, "SENS-9002", data.connect(path))
    assert (log.band_min_c, log.band_max_c) == (-80.0, -60.0)
    assert log.prior_lot_excursion_hours == 2.8 and log.current_leg_excursion_hours == 1.8
    assert log.sample_readings_c == [-70.0, -74.0, -54.2, -70.0]


def test_get_missing_returns_none(db):
    path, _ = db
    assert data.get(Account, "ACC-999", data.connect(path)) is None


def test_every_shipment_reference_resolves(db):
    path, _ = db
    con = data.connect(path)
    accounts = {a.account_id for a in data.all_rows(Account, con)}
    products = {p.product_id for p in data.all_rows(Product, con)}
    logs = {s.sensor_log_id for s in data.all_rows(SensorLog, con)}
    for s in data.all_rows(Shipment, con):
        assert s.account_id in accounts and s.product_id in products
        assert s.sensor_log_id in logs


def test_load_is_repeatable(tmp_path):
    p = tmp_path / "n.db"
    assert data.load_all(p) == data.load_all(p)


def test_does_not_modify_client_data(tmp_path):
    src = data.DATA_DIR
    before = {f.name: f.read_bytes() for f in src.iterdir() if f.is_file()}
    data.load_all(tmp_path / "n.db")
    assert before == {f.name: f.read_bytes() for f in src.iterdir() if f.is_file()}


def test_bad_boolean_is_rejected(tmp_path):
    shutil.copytree(data.DATA_DIR, tmp_path / "x")
    f = tmp_path / "x" / "shipments.csv"
    f.write_text(f.read_text().replace(",false,SENS-9001", ",maybe,SENS-9001", 1))
    with pytest.raises(DataError):
        data.load_all(tmp_path / "n.db", tmp_path / "x")
    assert not (tmp_path / "n.db").exists()  # nothing written on failure


def test_stale_snapshot_is_rejected(tmp_path):
    shutil.copytree(data.DATA_DIR, tmp_path / "x")
    f = tmp_path / "x" / "regulatory_rules.json"
    f.write_text(f.read_text().replace("2026-12-01", "2026-11-30"))
    with pytest.raises(DataError, match="expected 2026-12-01"):
        data.load_all(tmp_path / "n.db", tmp_path / "x")


def test_missing_export_is_rejected(tmp_path):
    shutil.copytree(data.DATA_DIR, tmp_path / "x")
    (tmp_path / "x" / "staff_authority.csv").unlink()
    with pytest.raises(DataError, match="staff_authority.csv"):
        data.load_all(tmp_path / "n.db", tmp_path / "x")


def test_connect_without_db_raises(tmp_path):
    with pytest.raises(DataError):
        data.connect(tmp_path / "missing.db")


def test_a_fresh_checkout_builds_the_database_on_first_import(tmp_path):
    root = data.ROOT
    shutil.copytree(root / "northstar_pilot", tmp_path / "northstar_pilot", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(root / "client_data" / "structured_exports", tmp_path / "client_data" / "structured_exports")
    assert not (tmp_path / "northstar.db").exists()
    p = subprocess.run([sys.executable, "-c", "from northstar_pilot import data; print(data.ROOT)"],
                       cwd=tmp_path, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert (tmp_path / "northstar.db").exists()
