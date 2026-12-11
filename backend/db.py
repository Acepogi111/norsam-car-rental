import os
import sqlite3
import datetime as dt
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  full_name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  phone TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('customer','admin','driver')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS cars (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  plate_no TEXT NOT NULL UNIQUE,
  type TEXT NOT NULL CHECK (type IN ('Van','MPV','Sedan')),
  seats INTEGER NOT NULL,
  rate_self_drive INTEGER NOT NULL,
  rate_with_driver INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'available' CHECK (status IN ('available','maintenance')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  car_id INTEGER NOT NULL REFERENCES cars(id),
  driver_id INTEGER REFERENCES users(id),
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  rental_type TEXT NOT NULL CHECK (rental_type IN ('self_drive','with_driver')),
  pickup_place TEXT NOT NULL,
  id_doc_path TEXT,
  total_amount INTEGER NOT NULL,
  deposit_amount INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','approved','rejected','cancelled','active','completed')),
  late_alert_sent INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (end_date >= start_date)
);
CREATE INDEX IF NOT EXISTS idx_bookings_car_dates ON bookings(car_id, start_date, end_date);
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER NOT NULL REFERENCES bookings(id),
  method TEXT NOT NULL CHECK (method IN ('gcash','bank_transfer','cash')),
  amount INTEGER NOT NULL,
  reference_no TEXT,
  receipt_path TEXT,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','paid','rejected')),
  confirmed_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  confirmed_at TEXT
);
CREATE TABLE IF NOT EXISTS gps_positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  car_id INTEGER NOT NULL REFERENCES cars(id),
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  speed REAL NOT NULL DEFAULT 0,
  recorded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER NOT NULL UNIQUE REFERENCES bookings(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  comment TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id),
  booking_id INTEGER REFERENCES bookings(id),
  event_type TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'sms',
  recipient TEXT NOT NULL,
  message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sent','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  sent_at TEXT
);
CREATE TABLE IF NOT EXISTS dead_letters (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notification_id INTEGER REFERENCES notifications(id),
  routing_key TEXT NOT NULL,
  payload TEXT NOT NULL,
  error TEXT NOT NULL,
  retry_count INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'dead' CHECK (status IN ('dead','replayed')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id),
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  detail TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path):
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def audit(db, user_id, action, entity, entity_id=None, detail=""):
    db.execute("INSERT INTO audit_logs(user_id,action,entity,entity_id,detail) VALUES (?,?,?,?,?)",
               (user_id, action, entity, entity_id, detail))


def init_db(cfg, hash_fn):
    """Create tables and (first run only) load demo data."""
    conn = connect(cfg["DB_PATH"])
    conn.executescript(SCHEMA)
    if cfg["SEED"] and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        _seed(conn, cfg, hash_fn)
    conn.close()


def _seed(c, cfg, hash_fn):
    today = dt.date.today()
    d = lambda n: (today + dt.timedelta(days=n)).isoformat()
    users = [("Owner Admin", "admin@norsam.ph", "09171234567", "Admin@123", "admin"),
             ("Dodong Driver", "driver@norsam.ph", "09181234567", "Driver@123", "driver"),
             ("Maria Demo", "demo@norsam.ph", "09191234567", "Demo@123", "customer"),
             ("Ben Reyes", "ben@norsam.ph", "09201234567", "Demo@123", "customer")]
    for n, e, p, pw, r in users:
        c.execute("INSERT INTO users(full_name,email,phone,password_hash,role) VALUES (?,?,?,?,?)", (n, e, p, hash_fn(pw), r))
    cars = [("Toyota Hiace", "NAB 1234", "Van", 12, 4500, 5500), ("Toyota Avanza", "NCD 5678", "MPV", 7, 2800, 3500),
            ("Honda City", "NEF 9012", "Sedan", 5, 2000, 2800), ("Toyota Innova", "NGH 3456", "MPV", 8, 3200, 4000),
            ("Toyota Vios", "NJK 7890", "Sedan", 5, 1800, 2500)]
    for n, pl, t, s, a, b in cars:
        c.execute("INSERT INTO cars(name,plate_no,type,seats,rate_self_drive,rate_with_driver) VALUES (?,?,?,?,?,?)", (n, pl, t, s, a, b))
    # id: 3=Maria, 4=Ben ; cars 1 Hiace, 2 Avanza, 3 City
    def bk(uid, cid, s, e, typ, status, drv=None, rate=None, late=0):
        days = (dt.date.fromisoformat(e) - dt.date.fromisoformat(s)).days + 1
        rate = rate or (cars[cid - 1][5] if typ == "with_driver" else cars[cid - 1][4])
        return c.execute("INSERT INTO bookings(user_id,car_id,driver_id,start_date,end_date,rental_type,pickup_place,total_amount,deposit_amount,status,late_alert_sent) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (uid, cid, drv, s, e, typ, "Catarman Airport", rate * days, cfg["DEPOSIT"], status, late)).lastrowid
    def pay(bid, method, status="paid"):
        c.execute("INSERT INTO payments(booking_id,method,amount,status,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,datetime('now'))", (bid, method, cfg["DEPOSIT"], status, 1))
    b1 = bk(4, 1, d(-1), d(2), "with_driver", "active", 2); pay(b1, "gcash")
    b2 = bk(4, 2, d(-3), d(-1), "with_driver", "active", 2); pay(b2, "cash")
    b3 = bk(3, 3, d(15), d(17), "self_drive", "pending")
    b4 = bk(3, 5, d(-20), d(-18), "self_drive", "completed"); pay(b4, "bank_transfer")
    c.execute("INSERT INTO ratings(booking_id,user_id,stars,comment) VALUES (?,?,?,?)", (b4, 3, 5, "Clean car, smooth booking."))
