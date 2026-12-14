import secrets
import base64
import io
import datetime as dt
import logging
import os
import re
import uuid
import os
import os, smtplib
from email.message import EmailMessage
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText
import os, smtplib
from email.message import EmailMessage


from flask import Flask, g, jsonify, request, send_file, send_from_directory

from .late_alerts import send_late_email
from . import db as dbm
from .cache import Cache
from .config import BASE_DIR, Config
from .errors import ApiError
from .mapping import booking_request_to_row, haversine_km, normalize_phone, row_to_booking_dto
from .mq import make_broker
from .security import (check_password, hash_password, make_token, require_auth, setup_logging)
from .tasks import make_dead_handler, make_handler, notify
from .tracking import fetch_positions

log = logging.getLogger("norsam.api")
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ACTIVE_STATES = "('pending','approved','active')"

# ===== REAL GPS TRACKING STORE =====
# { booking_id: {lat, lng, speed, updated_at, car, plate, source} }
# Filled ONLY by real phone GPS via /api/gps/update — never simulated
GPS_STORE = {}

BOOKING_SQL = """
SELECT b.*, c.name AS car_name, c.type AS car_type, u.full_name AS customer_name, u.phone AS customer_phone,
       d.full_name AS driver_name,
       (SELECT id FROM payments p WHERE p.booking_id=b.id ORDER BY p.id DESC LIMIT 1) AS payment_id,
       (SELECT status FROM payments p WHERE p.booking_id=b.id ORDER BY p.id DESC LIMIT 1) AS payment_status,
       (SELECT method FROM payments p WHERE p.booking_id=b.id ORDER BY p.id DESC LIMIT 1) AS payment_method,
       (SELECT receipt_path FROM payments p WHERE p.booking_id=b.id ORDER BY p.id DESC LIMIT 1) AS receipt_path,
       (SELECT 1 FROM ratings r WHERE r.booking_id=b.id) AS rated
FROM bookings b JOIN cars c ON c.id=b.car_id JOIN users u ON u.id=b.user_id LEFT JOIN users d ON d.id=b.driver_id
"""

def create_app(overrides=None):
    app = Flask(__name__, static_folder=None)
    cfg = {k: getattr(Config, k) for k in dir(Config) if k.isupper()}
    cfg.update(overrides or {})
    app.config.update(cfg)
    app.json.sort_keys = False
    setup_logging(cfg["LOG_DIR"])
    os.makedirs(cfg["UPLOAD_DIR"], exist_ok=True)
    app.teardown_appcontext(dbm.close_db)

    with app.app_context():
        dbm.init_db(cfg, hash_password)
    app.cache = Cache(cfg["REDIS_URL"])
    app.broker = make_broker(cfg, make_handler(cfg), make_dead_handler(cfg))
    log.info("Started: cache=%s broker=%s", app.cache.mode, app.broker.mode)
    register_errors(app)
    register_routes(app)
    return app

# ---------------- helpers ----------------
def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "BAD_JSON", "Request body must be a JSON object.")
    return data

def need(data, *fields):
    missing = [f for f in fields if data.get(f) in (None, "")]
    if missing:
        raise ApiError(400, "VALIDATION", "Please fill in: " + ", ".join(m.replace("_", " ") for m in missing))

def parse_date(s, label):
    try:
        return dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        raise ApiError(400, "VALIDATION", f"{label} must be a valid date (YYYY-MM-DD).")

def save_image(app, data_url, prefix):
    """Validate an uploaded photo. MySQL mode keeps it IN the database (cloud disks such as Render's are ephemeral);
    SQLite mode keeps it as a private file and returns the file name."""
    m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url or "", re.S)
    if not m:
        raise ApiError(400, "VALIDATION", "Please upload a valid photo (PNG, JPG or WEBP).")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except Exception:
        raise ApiError(400, "VALIDATION", "That photo could not be read.")
    if len(raw) > app.config["MAX_UPLOAD_BYTES"]:
        raise ApiError(413, "TOO_LARGE", "Photo is too large (max 3 MB).")
    if app.config.get("DB_ENGINE") == "mysql":
        return data_url
    name = f"{prefix}_{uuid.uuid4().hex}.{m.group(1).replace('jpeg', 'jpg')}"
    with open(os.path.join(app.config["UPLOAD_DIR"], name), "wb") as f:
        f.write(raw)
    return name

def user_dto(u):
    return {"id": u["id"], "full_name": u["full_name"], "email": u["email"], "phone": u["phone"], "role": u["role"]}

def get_booking(db, bid, for_update=False):
    row = db.execute(BOOKING_SQL + " WHERE b.id=?", (bid,)).fetchone()
    if not row:
        raise ApiError(404, "NOT_FOUND", "Booking not found.")
    if g.role == "customer" and row["user_id"] != g.uid:
        raise ApiError(404, "NOT_FOUND", "Booking not found.")
    if g.role == "driver" and row["driver_id"] != g.uid:
        raise ApiError(404, "NOT_FOUND", "Booking not found.")
    return row

def overlap(db, car_id, start, end, ignore=None):
    q = f"SELECT 1 FROM bookings WHERE car_id=? AND status IN {ACTIVE_STATES} AND start_date<=? AND end_date>=?"
    args = [car_id, end, start]
    if ignore:
        q += " AND id<>?"
        args.append(ignore)
    return db.execute(q, args).fetchone() is not None

# ---------------- errors ----------------
def register_errors(app):
    @app.errorhandler(ApiError)
    def api_err(e):
        if e.status >= 500:
            log.error("%s %s", e.code, e.message)
        return jsonify({"error": {"code": e.code, "message": e.message}}), e.status

    @app.errorhandler(404)
    def nf(_):
        return jsonify({"error": {"code": "NOT_FOUND", "message": "Resource not found."}}), 404

    @app.errorhandler(405)
    def na(_):
        return jsonify({"error": {"code": "METHOD_NOT_ALLOWED", "message": "Method not allowed."}}), 405

    @app.errorhandler(Exception)
    def boom(e):
        log.exception("Unhandled error on %s %s", request.method, request.path)
        return jsonify({"error": {"code": "SERVER_ERROR", "message": "Something went wrong. Please try again."}}), 500

# ---------------- routes ----------------
def register_routes(app):
    cfg = app.config

    def invalidate():
        app.cache.invalidate("cars:")
        app.cache.invalidate("reports:")

    def admins(db):
        return db.execute("SELECT * FROM users WHERE role='admin'").fetchall()

    # ----- frontend -----
    fe = os.path.join(BASE_DIR, "frontend")

    @app.get("/")
    def index():
        return send_from_directory(fe, "index.html")

    @app.get("/static/<path:p>")
    def static_files(p):
        return send_from_directory(fe, p)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "cache": app.cache.mode, "broker": app.broker.mode,
                "sms": "semaphore" if cfg["SEMAPHORE_API_KEY"] else "simulated",
                "gps": "phone-gps" if GPS_STORE else ("traccar" if cfg["TRACCAR_URL"] else "simulated")}

    # ----- auth -----
    @app.post("/api/register")
    def register():
        d = body()
        need(d, "full_name", "email", "phone", "password")
        email = d["email"].strip().lower()
        phone = normalize_phone(d["phone"])
        if not EMAIL_RX.match(email):
            raise ApiError(400, "VALIDATION", "Please enter a valid email address.")
        if not phone:
            raise ApiError(400, "VALIDATION", "Phone must be a PH mobile number, e.g. 09171234567.")
        pw = d["password"]
        if len(pw) < 8 or not re.search(r"\d", pw) or not re.search(r"[A-Za-z]", pw):
            raise ApiError(400, "VALIDATION", "Password needs at least 8 characters with letters and numbers.")
        if not d.get("consent"):
            raise ApiError(400, "VALIDATION", "Please accept the Data Privacy notice to continue.")
        db = dbm.get_db()
        if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise ApiError(409, "EMAIL_TAKEN", "That email is already registered.")
        uid = db.execute("INSERT INTO users(full_name,email,phone,password_hash,role) VALUES (?,?,?,?, 'customer')",
                         (d["full_name"].strip(), email, phone, hash_password(pw))).lastrowid
        dbm.audit(db, uid, "register", "user", uid)
        log.info("New customer registered email=%s phone=%s", email, phone)
        u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        return {"token": make_token(u), "user": user_dto(u)}, 201

    @app.post("/api/login")
    def login():
        d = body()
        need(d, "email", "password")
        db = dbm.get_db()
        u = db.execute("SELECT * FROM users WHERE email=?", (d["email"].strip().lower(),)).fetchone()
        if not u or not check_password(d["password"], u["password_hash"]):
            log.warning("Failed login for %s", d["email"])
            raise ApiError(401, "BAD_CREDENTIALS", "Wrong email or password.")
        log.info("Login ok user=%s role=%s", u["email"], u["role"])
        return {"token": make_token(u), "user": user_dto(u)}

    @app.post("/api/forgot-password")
    def forgot_password():
        d = body()
        need(d, "email")
        email = d["email"].strip().lower()
        db = dbm.get_db()
        u = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        # Always say success, even if email doesn't exist
        # So attacker can't guess which emails are registered
        if u:
            token = secrets.token_urlsafe(32)
            expires = (datetime.now() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
            # Table already exists in TiDB + local MySQL - do NOT create it here
            # Old code used SQLite AUTOINCREMENT syntax which crashes MySQL/TiDB
            # Render uses SQLite with fresh DB, TiDB/MySQL already has the table.
            # Try SQLite syntax first, fall back to MySQL syntax. If table exists, both are no-ops.
            try:
                db.execute("""CREATE TABLE IF NOT EXISTS password_resets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    token TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )""")
            except Exception:
                try:
                    db.execute("""CREATE TABLE IF NOT EXISTS password_resets (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        email VARCHAR(255) NOT NULL,
                        token VARCHAR(255) NOT NULL,
                        expires_at DATETIME NOT NULL
                    )""")
                except Exception:
                    pass
            db.execute(
                "INSERT INTO password_resets(email, token, expires_at) VALUES (?,?,?)",
                (email, token, expires),
            )
            getattr(db, 'commit', lambda: None)()
            # Send real Gmail - same env you use for late alerts
            try:
                # Frontend route is #/reset/<token>, NOT reset.html?token=
                reset_link = f"{request.host_url.rstrip('/')}/#/reset/{token}"
                msg = MIMEText(f"Click this link to reset your NORSAM password (valid for 15 minutes):\n\n{reset_link}\n\nIf you didn't request this, ignore this email.")
                msg["Subject"] = "NORSAM: Reset Your Password"
                msg["From"] = os.environ.get("EMAIL_SENDER")
                msg["To"] = email
                with smtplib.SMTP("smtp.gmail.com", 587) as s:
                    s.starttls()
                    s.login(os.environ.get("EMAIL_SENDER"), os.environ.get("EMAIL_APP_PASSWORD"))
                    s.send_message(msg)
                log.info("Password reset email sent to %s", email)
            except Exception as e:
                log.warning("Reset email failed for %s: %s", email, e)
        return {"message": "If this email is registered, a reset link was sent."}

    @app.post("/api/reset-password")
    def reset_password():
        d = body()
        need(d, "token", "password")
        db = dbm.get_db()
        row = db.execute(
            "SELECT * FROM password_resets WHERE token=? AND used=0",
            (d["token"],),
        ).fetchone()
        if not row:
            raise ApiError(400, "INVALID_TOKEN", "Invalid or already used link.")
        # Check expiry in Python so it works on both MySQL and SQLite
        try:
            exp = datetime.strptime(str(row["expires_at"]), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            exp = datetime.fromisoformat(str(row["expires_at"]))
        if datetime.now() > exp:
            raise ApiError(400, "EXPIRED_TOKEN", "Link expired. Request a new one.")
        db.execute(
            "UPDATE users SET password_hash=? WHERE email=?",
            (hash_password(d["password"]), row["email"]),
        )
        db.execute("UPDATE password_resets SET used=1 WHERE token=?", (d["token"],))
        getattr(db, 'commit', lambda: None)()
        return {"message": "Password reset successful. You can now login."}

    @app.get("/api/me")
    @require_auth()
    def me():
        u = dbm.get_db().execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()
        if not u:
            raise ApiError(401, "AUTH_REQUIRED", "Please log in again.")
        return user_dto(u)

    # ----- cars (read-heavy -> Redis) -----
    def cars_with_availability(db, start, end, ctype):
        out = []
        for c in db.execute("SELECT * FROM cars ORDER BY id").fetchall():
            if ctype and c["type"] != ctype:
                continue
            busy = overlap(db, c["id"], start, end)
            out.append({"id": c["id"], "name": c["name"], "type": c["type"], "seats": c["seats"], "plate_no": c["plate_no"],
                        "rate_self_drive": c["rate_self_drive"], "rate_with_driver": c["rate_with_driver"],
                        "status": c["status"], "available": c["status"] == "available" and not busy})
        return out

    @app.get("/api/cars")
    @require_auth()
    def list_cars():
        today = dt.date.today().isoformat()
        start, end = request.args.get("start", today), request.args.get("end") or request.args.get("start", today)
        parse_date(start, "Start date"); parse_date(end, "End date")
        ctype = request.args.get("type", "")
        key = f"cars:{start}:{end}:{ctype}"
        hit = app.cache.get(key)
        g.cache_state = "HIT" if hit is not None else "MISS"
        if hit is None:
            hit = cars_with_availability(dbm.get_db(), start, end, ctype)
            app.cache.set(key, hit, cfg["CACHE_TTL"])
        return jsonify(hit)

    @app.get("/api/cars/<int:cid>")
    @require_auth()
    def car_detail(cid):
        db = dbm.get_db()
        c = db.execute("SELECT * FROM cars WHERE id=?", (cid,)).fetchone()
        if not c:
            raise ApiError(404, "NOT_FOUND", "Car not found.")
        return dict(c)

    @app.get("/api/cars/<int:cid>/availability")
    @require_auth()
    def availability(cid):
        db = dbm.get_db()
        rows = db.execute(f"SELECT start_date,end_date FROM bookings WHERE car_id=? AND status IN {ACTIVE_STATES} AND end_date>=? ORDER BY start_date",
                          (cid, dt.date.today().isoformat())).fetchall()
        return {"car_id": cid, "taken": [dict(r) for r in rows]}

    @app.post("/api/cars")
    @require_auth("admin")
    def add_car():
        d = body()
        need(d, "name", "plate_no", "type", "seats", "rate_self_drive", "rate_with_driver")
        db = dbm.get_db()
        try:
            cid = db.execute("INSERT INTO cars(name,plate_no,type,seats,rate_self_drive,rate_with_driver) VALUES (?,?,?,?,?,?)",
                             (d["name"], d["plate_no"], d["type"], int(d["seats"]), int(d["rate_self_drive"]), int(d["rate_with_driver"]))).lastrowid
        except Exception as e:
            raise ApiError(400, "VALIDATION", "Could not save car (duplicate plate or invalid type).") from e
        dbm.audit(db, g.uid, "create", "car", cid)
        invalidate()
        return {"id": cid}, 201

    @app.patch("/api/cars/<int:cid>")
    @require_auth("admin")
    def edit_car(cid):
        d = body()
        db = dbm.get_db()
        if not db.execute("SELECT 1 FROM cars WHERE id=?", (cid,)).fetchone():
            raise ApiError(404, "NOT_FOUND", "Car not found.")
        for f in ("status", "rate_self_drive", "rate_with_driver"):
            if f in d:
                if f == "status" and d[f] not in ("available", "maintenance"):
                    raise ApiError(400, "VALIDATION", "Invalid status.")
                db.execute(f"UPDATE cars SET {f}=? WHERE id=?", (d[f], cid))
        dbm.audit(db, g.uid, "update", "car", cid, str(list(d)))
        invalidate()
        return {"ok": True}

    # ----- bookings -----
    @app.post("/api/bookings")
    @require_auth("customer")
    def create_booking():
        d = body()
        need(d, "car_id", "start_date", "end_date", "rental_type", "pickup_place")
        if d["rental_type"] not in ("self_drive", "with_driver"):
            raise ApiError(400, "VALIDATION", "Rental type must be self_drive or with_driver.")
        s, e = parse_date(d["start_date"], "Start date"), parse_date(d["end_date"], "End date")
        if s < dt.date.today():
            raise ApiError(400, "VALIDATION", "Start date cannot be in the past.")
        if e < s:
            raise ApiError(400, "VALIDATION", "End date must be on or after the start date.")
        if not d.get("accept_agreement"):
            raise ApiError(400, "VALIDATION", "Please accept the rental agreement.")
        db = dbm.get_db()
        car = db.execute("SELECT * FROM cars WHERE id=?", (d["car_id"],)).fetchone()
        if not car:
            raise ApiError(404, "NOT_FOUND", "Car not found.")
        if car["status"] != "available":
            raise ApiError(409, "CAR_UNAVAILABLE", "This car is under maintenance.")
        id_path = save_image(app, d.get("id_data"), "id")
        row = booking_request_to_row(d, car, g.uid, (e - s).days + 1, id_path, cfg["DEPOSIT"])
        db.execute("BEGIN IMMEDIATE")
        try:
            dbm.lock_car(db, car["id"])
            if overlap(db, car["id"], d["start_date"], d["end_date"]):
                db.execute("ROLLBACK")
                raise ApiError(409, "DOUBLE_BOOKING", "Sorry, those dates were just taken. Please choose other dates.")
            cols = ("user_id", "car_id", "start_date", "end_date", "rental_type", "pickup_place", "id_doc_path", "total_amount", "deposit_amount")
            bid = db.execute(f"INSERT INTO bookings({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(row[c] for c in cols)).lastrowid
            dbm.audit(db, g.uid, "create", "booking", bid)
            db.execute("COMMIT")
        except ApiError:
            raise
        except Exception:
            db.execute("ROLLBACK")
            raise
        invalidate()
        b = row_to_booking_dto(db.execute(BOOKING_SQL + " WHERE b.id=?", (bid,)).fetchone())
        cust = db.execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()
        notify(db, app.broker, "booking.created", b, cust)
        for a in admins(db):
            notify(db, app.broker, "booking.created", b, a)
        return {"booking_id": bid, "status": "pending", "rate_per_day": b["rate_per_day"], "total_amount": b["total_amount"],
                "message": "Booking received. Please wait for approval."}, 201

    @app.get("/api/bookings")
    @require_auth()
    def list_bookings():
        db = dbm.get_db()
        q, args = BOOKING_SQL, []
        if g.role == "customer":
            q += " WHERE b.user_id=?"; args = [g.uid]
        elif g.role == "driver":
            q += " WHERE b.driver_id=?"; args = [g.uid]
        status = request.args.get("status")
        if status:
            q += (" AND" if args else " WHERE") + " b.status=?"; args.append(status)
        q += " ORDER BY b.id DESC"
        return jsonify([row_to_booking_dto(r) for r in db.execute(q, args).fetchall()])

    @app.get("/api/bookings/<int:bid>")
    @require_auth()
    def one_booking(bid):
        return row_to_booking_dto(get_booking(dbm.get_db(), bid))

    def transition(bid, allowed_from, new_status, event=None, actor_note=""):
        db = dbm.get_db()
        b = get_booking(db, bid)
        if b["status"] not in allowed_from:
            raise ApiError(409, "BAD_STATE", f"A {b['status']} booking cannot be changed this way.")
        db.execute("UPDATE bookings SET status=?, updated_at=datetime('now') WHERE id=?", (new_status, bid))
        dbm.audit(db, g.uid, new_status, "booking", bid, actor_note)
        invalidate()
        if event:
            dto = row_to_booking_dto(db.execute(BOOKING_SQL + " WHERE b.id=?", (bid,)).fetchone())
            cust = db.execute("SELECT * FROM users WHERE id=?", (b["user_id"],)).fetchone()
            notify(db, app.broker, event, dto, cust)
        return {"id": bid, "status": new_status}

    @app.patch("/api/bookings/<int:bid>/cancel")
    @require_auth("customer")
    def cancel(bid):
        return transition(bid, ("pending", "approved"), "cancelled", "booking.cancelled")

    @app.patch("/api/bookings/<int:bid>/approve")
    @require_auth("admin")
    def approve(bid):
        d = request.get_json(silent=True) or {}
        db = dbm.get_db()
        if d.get("driver_id"):
            if not db.execute("SELECT 1 FROM users WHERE id=? AND role='driver'", (d["driver_id"],)).fetchone():
                raise ApiError(400, "VALIDATION", "Selected driver does not exist.")
        res = transition(bid, ("pending",), "approved", "booking.approved", f"driver={d.get('driver_id')}")
        if d.get("driver_id"):
            db.execute("UPDATE bookings SET driver_id=? WHERE id=?", (d["driver_id"], bid))
        return res

    @app.patch("/api/bookings/<int:bid>/reject")
    @require_auth("admin")
    def reject(bid):
        return transition(bid, ("pending",), "rejected", "booking.rejected")

    @app.patch("/api/bookings/<int:bid>/pickup")
    @require_auth("admin")
    def pickup(bid):
        b = get_booking(dbm.get_db(), bid)
        if b["payment_status"] != "paid":
            raise ApiError(409, "PAYMENT_REQUIRED", "Deposit must be confirmed before pick-up.")
        return transition(bid, ("approved",), "active")

    @app.patch("/api/bookings/<int:bid>/return")
    @require_auth("admin")
    def car_return(bid):
        return transition(bid, ("active",), "completed", "rental.completed")

    # ----- payments -----
    @app.post("/api/bookings/<int:bid>/payment")
    @require_auth("customer")
    def pay(bid):
        d = body()
        need(d, "method")
        if d["method"] not in ("gcash", "bank_transfer", "cash"):
            raise ApiError(400, "VALIDATION", "Choose GCash, bank transfer or cash.")
        db = dbm.get_db()
        b = get_booking(db, bid)
        if b["status"] != "approved":
            raise ApiError(409, "BAD_STATE", "Payment is only possible after the booking is approved.")
        if b["payment_status"] in ("pending", "paid"):
            raise ApiError(409, "ALREADY_PAID", "A payment was already submitted for this booking.")
        ref = (d.get("reference_no") or "").strip()
        if ref and not re.fullmatch(r"[A-Za-z0-9]{6,20}", ref):
            raise ApiError(400, "VALIDATION", "Reference number must be 6-20 letters/numbers.")
        receipt = save_image(app, d.get("receipt_data"), "receipt") if d["method"] != "cash" else None
        pid = db.execute("INSERT INTO payments(booking_id,method,amount,reference_no,receipt_path) VALUES (?,?,?,?,?)",
                         (bid, d["method"], b["deposit_amount"], ref or None, receipt)).lastrowid
        dbm.audit(db, g.uid, "submit", "payment", pid)
        return {"payment_id": pid, "status": "pending"}, 201

    def review_payment(pid, status, event):
        db = dbm.get_db()
        p = db.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
        if not p:
            raise ApiError(404, "NOT_FOUND", "Payment not found.")
        if p["status"] != "pending":
            raise ApiError(409, "BAD_STATE", "This payment was already reviewed.")
        db.execute("UPDATE payments SET status=?, confirmed_by=?, confirmed_at=datetime('now') WHERE id=?", (status, g.uid, pid))
        dbm.audit(db, g.uid, status, "payment", pid)
        invalidate()
        row = db.execute(BOOKING_SQL + " WHERE b.id=?", (p["booking_id"],)).fetchone()
        cust = db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
        notify(db, app.broker, event, row_to_booking_dto(row), cust)
        return {"payment_id": pid, "status": status}

    @app.patch("/api/payments/<int:pid>/confirm")
    @require_auth("admin")
    def confirm_payment(pid):
        return review_payment(pid, "paid", "payment.confirmed")

    @app.patch("/api/payments/<int:pid>/reject")
    @require_auth("admin")
    def reject_payment(pid):
        return review_payment(pid, "rejected", "payment.rejected")

    # ----- private files (ID / receipts): admin or the owner only -----
    @app.get("/api/bookings/<int:bid>/file/<kind>")
    @require_auth("customer", "admin")
    def get_file(bid, kind):
        b = get_booking(dbm.get_db(), bid)
        path = b["id_doc_path"] if kind == "id" else b["receipt_path"] if kind == "receipt" else None
        if not path:
            raise ApiError(404, "NOT_FOUND", "No file uploaded.")
        if path.startswith("data:" + "image"):
            head, b64 = path.split(",", 1)
            return send_file(io.BytesIO(base64.b64decode(b64)), mimetype=head[5:].split(";")[0])
        full = os.path.join(cfg["UPLOAD_DIR"], os.path.basename(path))
        if not os.path.exists(full):
            raise ApiError(404, "NOT_FOUND", "The uploaded file is no longer available.")
        return send_file(full)

    # ----- ratings -----
    @app.post("/api/ratings")
    @require_auth("customer")
    def rate():
        d = body()
        need(d, "booking_id", "stars")
        if not isinstance(d["stars"], int) or not 1 <= d["stars"] <= 5:
            raise ApiError(400, "VALIDATION", "Stars must be a whole number from 1 to 5.")
        db = dbm.get_db()
        b = get_booking(db, d["booking_id"])
        if b["status"] != "completed":
            raise ApiError(409, "BAD_STATE", "You can rate only completed rentals.")
        if b["rated"]:
            raise ApiError(409, "ALREADY_RATED", "You already rated this rental.")
        db.execute("INSERT INTO ratings(booking_id,user_id,stars,comment) VALUES (?,?,?,?)",
                   (b["id"], g.uid, d["stars"], (d.get("comment") or "")[:500]))
        return {"ok": True}, 201

    # ----- notifications (SMS inbox) -----
    @app.get("/api/notifications")
    @require_auth()
    def my_notifications():
        rows = dbm.get_db().execute("SELECT id,booking_id,event_type,message,status,attempts,created_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 30", (g.uid,)).fetchall()
        return jsonify([dict(r) for r in rows])

    # ===== REAL GPS TRACKING (IMPROVED - ONLY THIS SECTION CHANGED) =====
    @app.post("/api/gps/update")
    def gps_update():
        """Called by driver/customer phone every 10s with REAL browser GPS.
        No auth check here on purpose: driver phone may be logged out / different account.
        Validates lat/lng so fake / empty data cannot pollute the map."""
        d = request.get_json(silent=True) or {}
        try:
            lat = float(d.get("lat"))
            lng = float(d.get("lng"))
        except (TypeError, ValueError):
            raise ApiError(400, "VALIDATION", "lat and lng are required.")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ApiError(400, "VALIDATION", "Invalid coordinates.")
        try:
            speed = float(d.get("speed") or 0)
        except (TypeError, ValueError):
            speed = 0
        bid = str(d.get("booking_id") or "demo")
        GPS_STORE[bid] = {
            "booking_id": bid,
            "car": d.get("car") or "Toyota Vios",
            "plate": d.get("plate") or "NAB 1234",
            "lat": lat,
            "lng": lng,
            "speed": speed,
            "updated_at": datetime.now().isoformat(),
            "source": "phone-gps",
        }
        return jsonify({"ok": True, "saved": GPS_STORE[bid]})

    @app.get("/api/gps/live")
    def gps_live():
        """Admin Live Map polls this every 10s. Returns ONLY real GPS points."""
        return jsonify({"cars": list(GPS_STORE.values())})

    # ----- GPS tracking (admin) -----
    @app.get("/api/tracking/cars")
    @require_auth("admin")
    def tracking():
        db = dbm.get_db()
        today = dt.date.today().isoformat()
        rented = db.execute(BOOKING_SQL + " WHERE b.status='active'").fetchall()
        # Traccar / simulated fallback — used ONLY if no real phone GPS for that booking
        fresh = {p["car_id"]: p for p in fetch_positions(cfg, [r["car_id"] for r in rented])}
        out = []
        for r in rented:
            # 1) REAL GPS FIRST — from driver phone
            real = GPS_STORE.get(str(r["id"])) or GPS_STORE.get(str(r["car_id"])) or GPS_STORE.get("demo")
            if real:
                p = {"latitude": real["lat"], "longitude": real["lng"], "speed": real["speed"]}
                source = "phone-gps"
                # Save real point to history too
                db.execute("INSERT INTO gps_positions(car_id,latitude,longitude,speed) VALUES (?,?,?,?)", (r["car_id"], p["latitude"], p["longitude"], p["speed"]))
            else:
                # 2) Fallback: Traccar / simulated
                p = fresh.get(r["car_id"])
                source = "traccar" if cfg.get("TRACCAR_URL") else "simulated"
                if p:
                    db.execute("INSERT INTO gps_positions(car_id,latitude,longitude,speed) VALUES (?,?,?,?)", (r["car_id"], p["latitude"], p["longitude"], p["speed"]))
                else:
                    last = db.execute("SELECT * FROM gps_positions WHERE car_id=? ORDER BY id DESC LIMIT 1", (r["car_id"],)).fetchone()
                    p = dict(last) if last else None
                    source = "last-known" if p else "offline"
            state = "offline" if not p else "late" if today > r["end_date"] else (
                "off_area" if haversine_km(cfg["HOME"], (p["latitude"], p["longitude"])) > cfg["GEOFENCE_KM"] else "on_time")
            if state in ("late", "off_area") and not r["late_alert_sent"]:
                db.execute("UPDATE bookings SET late_alert_sent=1 WHERE id=?", (r["id"],))
                dto = row_to_booking_dto(r)
                ev = "gps.late" if state == "late" else "gps.offarea"
                cust = db.execute("SELECT * FROM users WHERE id=?", (r["user_id"],)).fetchone()
                for rec in [cust, *admins(db)]:
                    notify(db, app.broker, ev, dto, rec)
                if state == "late" and cust and cust["email"]:
                    send_late_email(
                        cust["email"],
                        cust["full_name"],
                        r["car_name"],
                        r["end_date"]
                    )
            out.append({"booking_id": r["id"], "car_id": r["car_id"], "car_name": r["car_name"], "customer_name": r["customer_name"],
                        "end_date": r["end_date"], "state": state, "source": source,
                        "latitude": p and p["latitude"], "longitude": p and p["longitude"], "speed": p and p["speed"]})
        return jsonify({"home": cfg["HOME"], "cars": out})

    # ----- reports (read-heavy -> Redis) -----
    @app.get("/api/reports/income")
    @require_auth("admin")
    def income():
        hit = app.cache.get("reports:income")
        g.cache_state = "HIT" if hit is not None else "MISS"
        if hit is None:
            db = dbm.get_db()
            total = db.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='paid'").fetchone()[0]
            by_day = db.execute("SELECT date(confirmed_at) d, SUM(amount) amt FROM payments WHERE status='paid' AND confirmed_at>=date('now','-6 days') GROUP BY d ORDER BY d").fetchall()
            popular = db.execute("SELECT c.name, COUNT(*) n FROM bookings b JOIN cars c ON c.id=b.car_id WHERE b.status NOT IN ('rejected','cancelled') GROUP BY c.id ORDER BY n DESC LIMIT 5").fetchall()
            counts = db.execute("SELECT status, COUNT(*) n FROM bookings GROUP BY status").fetchall()
            avg = db.execute("SELECT ROUND(AVG(stars),1) FROM ratings").fetchone()[0]
            hit = {"total_income": total, "by_day": [dict(r) for r in by_day], "popular_cars": [dict(r) for r in popular],
                   "bookings_by_status": {r["status"]: r["n"] for r in counts}, "avg_rating": avg}
            app.cache.set("reports:income", hit, cfg["CACHE_TTL"])
        return jsonify(hit)

    # ----- admin: drivers + Dead Letter Queue -----
    @app.get("/api/admin/drivers")
    @require_auth("admin")
    def drivers():
        return jsonify([dict(r) for r in dbm.get_db().execute("SELECT id, full_name FROM users WHERE role='driver'").fetchall()])

    @app.get("/api/admin/dlq")
    @require_auth("admin")
    def dlq():
        rows = dbm.get_db().execute("SELECT * FROM dead_letters ORDER BY id DESC LIMIT 50").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/admin/dlq/<int:did>/retry")
    @require_auth("admin")
    def dlq_retry(did):
        db = dbm.get_db()
        r = db.execute("SELECT * FROM dead_letters WHERE id=? AND status='dead'", (did,)).fetchone()
        if not r:
            raise ApiError(404, "NOT_FOUND", "Dead letter not found or already replayed.")
        import json
        db.execute("UPDATE dead_letters SET status='replayed' WHERE id=?", (did,))
        db.execute("UPDATE notifications SET status='queued' WHERE id=?", (r["notification_id"],))
        app.broker.publish(r["routing_key"], json.loads(r["payload"]))
        dbm.audit(db, g.uid, "replay", "dead_letter", did)
        return {"ok": True}

    @app.after_request
    def headers(resp):
        if hasattr(g, "cache_state"):
            resp.headers["X-Cache"] = g.cache_state
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store" if request.path.startswith("/api") else "no-cache"
        return resp

def main():
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False, threaded=True)

if __name__ == "__main__":
    main()

@app.post("/api/reset-by-email")
def reset_by_email():
    from werkzeug.security import generate_password_hash
    data = request.get_json(force=True, silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    new_pw = data.get("new_password") or data.get("password") or ""
    if not email or not new_pw:
        return {"error": "Email and new password required"}, 400
    if len(new_pw) < 6:
        return {"error": "Password must be at least 6 characters"}, 400
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u:
        # Same generic message, so attacker can't test which emails exist
        return {"message": "If this email is registered, password was changed."}
    # u can be dict or tuple - handle both
    try:
        uid = u["id"]
    except Exception:
        uid = u[0]
    db.execute(
        "UPDATE users SET password=? WHERE id=?",
        (generate_password_hash(new_pw), uid),
    )
    # Safe commit - works on SQLite, does nothing on MySQLConn
    getattr(db, 'commit', lambda: None)()
    return {"message": "Password changed. You can now log in."}


