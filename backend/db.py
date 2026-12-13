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

import datetime
import decimal
import re
import ssl

SCHEMA_MYSQL = [
"""CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  full_name VARCHAR(120) NOT NULL,
  email VARCHAR(190) NOT NULL UNIQUE,
  phone VARCHAR(20) NOT NULL,
  password_hash VARCHAR(100) NOT NULL,
  role ENUM('customer','admin','driver') NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS cars (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL,
  plate_no VARCHAR(20) NOT NULL UNIQUE,
  type ENUM('Van','MPV','Sedan') NOT NULL,
  seats INT NOT NULL,
  rate_self_drive INT NOT NULL,
  rate_with_driver INT NOT NULL,
  status ENUM('available','maintenance') NOT NULL DEFAULT 'available',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS bookings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  car_id INT NOT NULL,
  driver_id INT NULL,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  rental_type ENUM('self_drive','with_driver') NOT NULL,
  pickup_place VARCHAR(150) NOT NULL,
  id_doc_path MEDIUMTEXT NULL,
  total_amount INT NOT NULL,
  deposit_amount INT NOT NULL,
  status ENUM('pending','approved','rejected','cancelled','active','completed') NOT NULL DEFAULT 'pending',
  late_alert_sent TINYINT NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_bookings_car_dates (car_id, start_date, end_date),
  CONSTRAINT fk_bookings_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_bookings_car FOREIGN KEY (car_id) REFERENCES cars(id),
  CONSTRAINT fk_bookings_driver FOREIGN KEY (driver_id) REFERENCES users(id),
  CONSTRAINT chk_booking_dates CHECK (end_date >= start_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS payments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  booking_id INT NOT NULL,
  method ENUM('gcash','bank_transfer','cash') NOT NULL,
  amount INT NOT NULL,
  reference_no VARCHAR(20) NULL,
  receipt_path MEDIUMTEXT NULL,
  status ENUM('pending','paid','rejected') NOT NULL DEFAULT 'pending',
  confirmed_by INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  confirmed_at DATETIME NULL,
  CONSTRAINT fk_payments_booking FOREIGN KEY (booking_id) REFERENCES bookings(id),
  CONSTRAINT fk_payments_admin FOREIGN KEY (confirmed_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS gps_positions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  car_id INT NOT NULL,
  latitude DOUBLE NOT NULL,
  longitude DOUBLE NOT NULL,
  speed DOUBLE NOT NULL DEFAULT 0,
  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_gps_car FOREIGN KEY (car_id) REFERENCES cars(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS ratings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  booking_id INT NOT NULL UNIQUE,
  user_id INT NOT NULL,
  stars TINYINT NOT NULL,
  comment VARCHAR(500) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_ratings_booking FOREIGN KEY (booking_id) REFERENCES bookings(id),
  CONSTRAINT fk_ratings_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT chk_stars CHECK (stars BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS notifications (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  booking_id INT NULL,
  event_type VARCHAR(40) NOT NULL,
  channel VARCHAR(10) NOT NULL DEFAULT 'sms',
  recipient VARCHAR(20) NOT NULL,
  message TEXT NOT NULL,
  status ENUM('queued','sent','failed') NOT NULL DEFAULT 'queued',
  attempts INT NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  sent_at DATETIME NULL,
  CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users(id),
  CONSTRAINT fk_notif_booking FOREIGN KEY (booking_id) REFERENCES bookings(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS dead_letters (
  id INT AUTO_INCREMENT PRIMARY KEY,
  notification_id INT NULL,
  routing_key VARCHAR(60) NOT NULL,
  payload TEXT NOT NULL,
  error TEXT NOT NULL,
  retry_count INT NOT NULL,
  status ENUM('dead','replayed') NOT NULL DEFAULT 'dead',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_dead_notif FOREIGN KEY (notification_id) REFERENCES notifications(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
"""CREATE TABLE IF NOT EXISTS audit_logs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  action VARCHAR(40) NOT NULL,
  entity VARCHAR(40) NOT NULL,
  entity_id INT NULL,
  detail TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 /*T![auto_id_cache] AUTO_ID_CACHE=1 */""",
]

def translate_sql(sql: str) -> str:
    """SQLite-style SQL used in the app -> MySQL."""
    sql = sql.replace("?", "%s")
    sql = sql.replace("datetime('now')", "NOW()")
    sql = sql.replace("date('now','-6 days')", "DATE_SUB(CURDATE(), INTERVAL 6 DAY)")
    return re.sub(r"\bdate\((\w+)\)", r"DATE(\1)", sql)

class Row(dict):
    """MySQL row: works like sqlite3.Row (row['col'] and row[0]) and gives JSON-friendly values."""

    def __init__(self, items=()):
        super().__init__()
        for k, v in dict(items).items():
            if isinstance(v, datetime.datetime):
                v = v.strftime("%Y-%m-%d %H:%M:%S")
            elif isinstance(v, datetime.date):
                v = v.isoformat()
            elif isinstance(v, decimal.Decimal):
                v = int(v) if v == v.to_integral_value() else float(v)
            self[k] = v

    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)

def _ssl_kwargs(cfg):
    """Cloud MySQL (TiDB Cloud, etc.) requires TLS: set MYSQL_SSL=1."""
    return {"ssl": ssl.create_default_context()} if str(cfg.get("MYSQL_SSL", "")).lower() in ("1", "true", "yes") else {}

class MySQLConn:
    """Small wrapper so the rest of the app can keep using conn.execute(sql, params)."""

    def __init__(self, cfg):
        import pymysql

        class _Cursor(pymysql.cursors.DictCursor):
            dict_type = Row

        self.c = pymysql.connect(host=cfg["MYSQL_HOST"], port=int(cfg["MYSQL_PORT"]), user=cfg["MYSQL_USER"],
                                 password=cfg["MYSQL_PASSWORD"], database=cfg["MYSQL_DB"], charset="utf8mb4",
                                 cursorclass=_Cursor, autocommit=True, connect_timeout=15, **_ssl_kwargs(cfg))

    def execute(self, sql, params=()):
        word = sql.strip().upper()
        if word in ("BEGIN", "BEGIN IMMEDIATE"):
            return self.c.begin()
        if word == "COMMIT":
            return self.c.commit()
        if word == "ROLLBACK":
            return self.c.rollback()
        cur = self.c.cursor()
        cur.execute(translate_sql(sql), tuple(params) if params else None)
        return cur

    def close(self):
        self.c.close()

def lock_car(db, car_id):
    """Serialize concurrent bookings of the same car (MySQL row lock; SQLite already locked by BEGIN IMMEDIATE)."""
    if isinstance(db, MySQLConn):
        db.execute("SELECT id FROM cars WHERE id=? FOR UPDATE", (car_id,))

def _ensure_mysql_database(cfg):
    import pymysql
    try:
        c = pymysql.connect(host=cfg["MYSQL_HOST"], port=int(cfg["MYSQL_PORT"]), user=cfg["MYSQL_USER"],
                            password=cfg["MYSQL_PASSWORD"], charset="utf8mb4", autocommit=True, connect_timeout=15, **_ssl_kwargs(cfg))
    except Exception as e:
        raise RuntimeError(f"Cannot connect to MySQL at {cfg['MYSQL_HOST']}:{cfg['MYSQL_PORT']} as '{cfg['MYSQL_USER']}'. "
                           f"Is MySQL running (XAMPP > Start)? Check MYSQL_PASSWORD. Details: {e}") from e
    try:
        with c.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{cfg['MYSQL_DB']}` CHARACTER SET utf8mb4")
    except Exception:  # hosted databases often already exist / forbid CREATE DATABASE: connecting will tell us
        pass
    c.close()

def connect(cfg):
    if isinstance(cfg, str):
        cfg = {"DB_PATH": cfg}
    if cfg.get("DB_ENGINE") == "mysql":
        return MySQLConn(cfg)
    path = cfg["DB_PATH"]
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def get_db():
    if "db" not in g:
        g.db = connect(current_app.config)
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
    if cfg.get("DB_ENGINE") == "mysql":
        _ensure_mysql_database(cfg)
        conn = connect(cfg)
        for stmt in SCHEMA_MYSQL:
            conn.execute(stmt)
    else:
        conn = connect(cfg)
        conn.executescript(SCHEMA)
    if cfg["SEED"] and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        _seed(conn, cfg, hash_fn)
    conn.close()

def _seed(c, cfg, hash_fn):
    """Demo data. Uses the ids the database returns, and is all-or-nothing."""
    today = dt.date.today()
    d = lambda n: (today + dt.timedelta(days=n)).isoformat()
    c.execute("BEGIN")
    try:
        uid = {}
        for key, n, e, p, pw, r in [("admin", "Owner Admin", "admin@norsam.ph", "09171234567", "Admin@123", "admin"),
                                    ("driver", "Dodong Driver", "driver@norsam.ph", "09181234567", "Driver@123", "driver"),
                                    ("maria", "Maria Demo", "demo@norsam.ph", "09191234567", "Demo@123", "customer"),
                                    ("ben", "Ben Reyes", "ben@norsam.ph", "09201234567", "Demo@123", "customer")]:
            uid[key] = c.execute("INSERT INTO users(full_name,email,phone,password_hash,role) VALUES (?,?,?,?,?)",
                                 (n, e, p, hash_fn(pw), r)).lastrowid
        cars = [("【entity-Toyota¦canonical_name=Toyota】 Hiace", "NAB 1234", "Van", 12, 4500, 5500), ("【entity-Toyota¦canonical_name=Toyota】 Avanza", "NCD 5678", "MPV", 7, 2800, 3500),
                ("Honda City", "NEF 9012", "Sedan", 5, 2000, 2800), ("【entity-Toyota¦canonical_name=Toyota】 Innova", "NGH 3456", "MPV", 8, 3200, 4000),
                ("【entity-Toyota¦canonical_name=Toyota】 Vios", "NJK 7890", "Sedan", 5, 1800, 2500)]
        cid = []  # cid[0] = Hiace, [1] = Avanza, [2] = City, [3] = Innova, [4] = Vios
        for n, pl, t, s, a, b in cars:
            cid.append(c.execute("INSERT INTO cars(name,plate_no,type,seats,rate_self_drive,rate_with_driver) VALUES (?,?,?,?,?,?)",
                                 (n, pl, t, s, a, b)).lastrowid)

        def bk(user, ci, s, e, typ, status, drv=None):
            days = (dt.date.fromisoformat(e) - dt.date.fromisoformat(s)).days + 1
            rate = cars[ci][5] if typ == "with_driver" else cars[ci][4]
            return c.execute("INSERT INTO bookings(user_id,car_id,driver_id,start_date,end_date,rental_type,pickup_place,total_amount,deposit_amount,status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (uid[user], cid[ci], uid[drv] if drv else None, s, e, typ, "Catarman Airport", rate * days, cfg["DEPOSIT"], status)).lastrowid

        def pay(bid, method):
            c.execute("INSERT INTO payments(booking_id,method,amount,status,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,datetime('now'))",
                      (bid, method, cfg["DEPOSIT"], "paid", uid["admin"]))
        pay(bk("ben", 0, d(-1), d(2), "with_driver", "active", "driver"), "gcash")
        pay(bk("ben", 1, d(-3), d(-1), "with_driver", "active", "driver"), "cash")
        bk("maria", 2, d(15), d(17), "self_drive", "pending")
        done = bk("maria", 4, d(-20), d(-18), "self_drive", "completed"); pay(done, "bank_transfer")
        c.execute("INSERT INTO ratings(booking_id,user_id,stars,comment) VALUES (?,?,?,?)", (done, uid["maria"], 5, "Clean car, smooth booking."))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise