"""Tests for the database layer (backend/db.py): schema, seed data, constraints, audit log.

Run from the project root:   python -m pytest backend/test_db_adapter.py -v
"""
import sqlite3

import pytest
from flask import Flask

from backend import db as dbm

TABLES = {"users", "cars", "bookings", "payments", "gps_positions",
          "ratings", "notifications", "dead_letters", "audit_logs"}


def fake_hash(pw):
    return "hashed:" + pw


@pytest.fixture
def cfg(tmp_path):
    return {"DB_PATH": str(tmp_path / "test.db"), "SEED": True, "DEPOSIT": 1000}


@pytest.fixture
def conn(cfg):
    dbm.init_db(cfg, fake_hash)
    c = dbm.connect(cfg["DB_PATH"])
    yield c
    c.close()


def count(c, table):
    return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------- schema ----------
def test_init_creates_all_tables(conn):
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names


def test_init_twice_is_safe(cfg):
    dbm.init_db(cfg, fake_hash)
    dbm.init_db(cfg, fake_hash)  # must not crash or reseed
    c = dbm.connect(cfg["DB_PATH"])
    assert count(c, "users") == 4
    c.close()


def test_booking_date_index_exists(conn):
    idx = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_bookings_car_dates" in idx


# ---------- seed data ----------
def test_seed_loads_demo_data(conn):
    assert count(conn, "users") == 4
    assert count(conn, "cars") == 5
    assert count(conn, "bookings") == 4
    roles = {r["role"] for r in conn.execute("SELECT role FROM users")}
    assert roles == {"admin", "driver", "customer"}


def test_seed_hashes_passwords(conn):
    row = conn.execute("SELECT password_hash FROM users WHERE email='admin@norsam.ph'").fetchone()
    assert row["password_hash"] == "hashed:Admin@123"
    assert "Admin@123" != row["password_hash"]


def test_seed_off_gives_empty_database(tmp_path):
    cfg = {"DB_PATH": str(tmp_path / "empty.db"), "SEED": False, "DEPOSIT": 1000}
    dbm.init_db(cfg, fake_hash)
    c = dbm.connect(cfg["DB_PATH"])
    assert count(c, "users") == 0
    c.close()


# ---------- connection settings ----------
def test_foreign_keys_are_on(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_rows_support_column_names(conn):
    row = conn.execute("SELECT full_name, role FROM users WHERE id=1").fetchone()
    assert row["role"] == "admin"


# ---------- constraints (data integrity) ----------
def test_rejects_unknown_role(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users(full_name,email,phone,password_hash,role) VALUES ('X','x@x.ph','0917','h','hacker')")


def test_rejects_duplicate_email(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users(full_name,email,phone,password_hash,role) VALUES ('Dup','admin@norsam.ph','0917','h','customer')")


def test_rejects_duplicate_plate(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO cars(name,plate_no,type,seats,rate_self_drive,rate_with_driver) VALUES ('Dup','NAB 1234','Van',9,1,1)")


def test_rejects_invalid_car_type(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO cars(name,plate_no,type,seats,rate_self_drive,rate_with_driver) VALUES ('Bus','ZZZ 1','Bus',40,1,1)")


def test_rejects_booking_that_ends_before_it_starts(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO bookings(user_id,car_id,start_date,end_date,rental_type,pickup_place,total_amount,deposit_amount) "
                     "VALUES (3,1,'2030-01-10','2030-01-05','self_drive','Catarman',1,1)")


def test_rejects_booking_for_missing_user(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO bookings(user_id,car_id,start_date,end_date,rental_type,pickup_place,total_amount,deposit_amount) "
                     "VALUES (999,1,'2030-01-01','2030-01-02','self_drive','Catarman',1,1)")


def test_rejects_bad_star_rating(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO ratings(booking_id,user_id,stars) VALUES (1,3,6)")


def test_one_rating_per_booking(conn):
    # booking 4 is already rated by the seed data
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO ratings(booking_id,user_id,stars) VALUES (4,3,4)")


def test_rejects_invalid_payment_method(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO payments(booking_id,method,amount) VALUES (3,'bitcoin',1000)")


# ---------- audit log ----------
def test_audit_writes_a_row(conn):
    dbm.audit(conn, 1, "create", "car", 7, "test")
    row = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert (row["user_id"], row["action"], row["entity"], row["entity_id"], row["detail"]) == (1, "create", "car", 7, "test")


# ---------- per-request connection lifecycle ----------
def test_get_db_reuses_one_connection_per_request(cfg):
    dbm.init_db(cfg, fake_hash)
    app = Flask(__name__)
    app.config["DB_PATH"] = cfg["DB_PATH"]
    app.teardown_appcontext(dbm.close_db)
    with app.app_context():
        assert dbm.get_db() is dbm.get_db()


def test_connection_is_closed_after_request(cfg):
    dbm.init_db(cfg, fake_hash)
    app = Flask(__name__)
    app.config["DB_PATH"] = cfg["DB_PATH"]
    app.teardown_appcontext(dbm.close_db)
    with app.app_context():
        handle = dbm.get_db()
    with pytest.raises(sqlite3.ProgrammingError):
        handle.execute("SELECT 1")
