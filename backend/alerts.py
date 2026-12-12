"""Operational alerts for NorSam: looks for problems an admin should act on.

Checks (all read-only):
  - dead letters        SMS jobs that failed every retry and sit in the Dead Letter Queue
  - failed SMS          notifications marked failed in the last 24 hours
  - stuck queue         notifications still 'queued' after a few minutes (worker may be down)
  - overdue rentals     active bookings whose end date has passed
  - old pending         bookings waiting for approval too long
  - unreviewed payments payments waiting for admin review too long

Use it three ways:
  1. python -m backend.alerts            -> prints a report, exit code 0 ok / 1 warning / 2 critical
  2. from backend.alerts import collect_alerts  -> use inside an API route (see bottom of file)
  3. run_checks(db)                      -> same as collect_alerts but also writes to the log
"""
import json
import logging
import os
import sys

log = logging.getLogger("norsam.alerts")

SEVERITY_ORDER = {"ok": 0, "info": 1, "warning": 2, "critical": 3}


def _int_env(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def thresholds():
    """Limits can be changed with environment variables, no code edit needed."""
    return {
        "dlq_critical": _int_env("ALERT_DLQ_CRITICAL", 5),        # dead letters that make it critical
        "failed_sms_warn": _int_env("ALERT_FAILED_SMS_WARN", 3),  # failed SMS in 24h
        "queue_stuck_minutes": _int_env("ALERT_QUEUE_STUCK_MIN", 10),
        "pending_hours": _int_env("ALERT_PENDING_HOURS", 24),
        "payment_hours": _int_env("ALERT_PAYMENT_HOURS", 24),
    }


def _count(db, sql, args=()):
    return db.execute(sql, args).fetchone()[0]


def collect_alerts(db):
    """Return a list of alerts, worst first. Empty list means everything is fine."""
    t = thresholds()
    found = []

    def add(code, severity, count, message):
        if count:
            found.append({"code": code, "severity": severity, "count": count, "message": message})

    dead = _count(db, "SELECT COUNT(*) FROM dead_letters WHERE status='dead'")
    add("DLQ_NOT_EMPTY", "critical" if dead >= t["dlq_critical"] else "warning", dead,
        f"{dead} SMS job(s) failed all retries and are in the Dead Letter Queue. Review and retry them.")

    failed = _count(db, "SELECT COUNT(*) FROM notifications WHERE status='failed' AND created_at >= datetime('now','-1 day')")
    if failed >= t["failed_sms_warn"]:
        add("SMS_FAILURES", "warning", failed, f"{failed} SMS failed in the last 24 hours. Check the SMS provider and API key.")

    stuck = _count(db, "SELECT COUNT(*) FROM notifications WHERE status='queued' AND created_at <= datetime('now', ?)",
                   (f"-{t['queue_stuck_minutes']} minutes",))
    add("QUEUE_STUCK", "critical", stuck,
        f"{stuck} SMS have been queued for over {t['queue_stuck_minutes']} minutes. The worker or broker may be down.")

    overdue = _count(db, "SELECT COUNT(*) FROM bookings WHERE status='active' AND end_date < date('now')")
    add("RENTAL_OVERDUE", "warning", overdue, f"{overdue} active rental(s) are past their return date.")

    old_pending = _count(db, "SELECT COUNT(*) FROM bookings WHERE status='pending' AND created_at <= datetime('now', ?)",
                         (f"-{t['pending_hours']} hours",))
    add("BOOKING_WAITING", "info", old_pending, f"{old_pending} booking(s) have waited over {t['pending_hours']} hours for approval.")

    old_pay = _count(db, "SELECT COUNT(*) FROM payments WHERE status='pending' AND created_at <= datetime('now', ?)",
                     (f"-{t['payment_hours']} hours",))
    add("PAYMENT_WAITING", "info", old_pay, f"{old_pay} payment(s) have waited over {t['payment_hours']} hours for review.")

    found.sort(key=lambda a: -SEVERITY_ORDER[a["severity"]])
    return found


def overall(alerts):
    """Worst severity in the list, or 'ok'."""
    return max((a["severity"] for a in alerts), key=lambda s: SEVERITY_ORDER[s], default="ok")


def run_checks(db):
    """collect_alerts + write each alert to the log (shows up in logs/ for monitoring)."""
    alerts = collect_alerts(db)
    for a in alerts:
        level = {"critical": logging.ERROR, "warning": logging.WARNING}.get(a["severity"], logging.INFO)
        log.log(level, "ALERT %s (%s): %s", a["code"], a["severity"], a["message"])
    return alerts


def main(argv=None):
    from . import db as dbm
    from .config import Config

    argv = argv if argv is not None else sys.argv[1:]
    db = dbm.connect(Config.DB_PATH)
    try:
        alerts = run_checks(db)
    finally:
        db.close()
    state = overall(alerts)
    if "--json" in argv:
        print(json.dumps({"status": state, "alerts": alerts}, indent=2))
    else:
        print(f"NorSam alert status: {state.upper()}")
        for a in alerts:
            print(f"  [{a['severity'].upper():8}] {a['code']}: {a['message']}")
        if not alerts:
            print("  No problems found.")
    return {"ok": 0, "info": 0, "warning": 1, "critical": 2}[state]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())

# ---------------------------------------------------------------------------
# Optional: show alerts in the admin dashboard. Add this inside register_routes()
# in backend/app.py (next to the /api/admin/dlq route), and add
# `from .alerts import collect_alerts, overall` at the top of app.py:
#
#     @app.get("/api/admin/alerts")
#     @require_auth("admin")
#     def alerts():
#         found = collect_alerts(dbm.get_db())
#         return jsonify({"status": overall(found), "alerts": found})
# ---------------------------------------------------------------------------
