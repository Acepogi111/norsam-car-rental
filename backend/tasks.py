"""Background task logic (consumer side) and event publishing (producer side)."""
import json
import logging
from . import db as dbm
from .mapping import booking_event
from .sms import send_sms

log = logging.getLogger("norsam.tasks")


def make_handler(cfg):
    def handle(body):
        conn = dbm.connect(cfg["DB_PATH"])
        try:
            conn.execute("UPDATE notifications SET attempts=attempts+1 WHERE id=?", (body["notification_id"],))
            send_sms(cfg, {"to": body["to"], "message": body["message"]})
            conn.execute("UPDATE notifications SET status='sent', sent_at=datetime('now') WHERE id=?", (body["notification_id"],))
        finally:
            conn.close()
    return handle


def make_dead_handler(cfg):
    def dead(routing_key, body, error, retries):
        conn = dbm.connect(cfg["DB_PATH"])
        try:
            conn.execute("UPDATE notifications SET status='failed' WHERE id=?", (body.get("notification_id"),))
            conn.execute("INSERT INTO dead_letters(notification_id,routing_key,payload,error,retry_count) VALUES (?,?,?,?,?)",
                         (body.get("notification_id"), routing_key, json.dumps(body), error, retries))
        finally:
            conn.close()
        log.error("DEAD LETTER rk=%s notification=%s after %s tries: %s (email fallback flagged for admin)",
                  routing_key, body.get("notification_id"), retries, error)
    return dead


def notify(db, broker, event_type, booking: dict, recipient):
    """Save a notification row, then publish it to the queue (publish-subscribe)."""
    evt = booking_event(event_type, booking, dict(recipient))
    nid = db.execute("INSERT INTO notifications(user_id,booking_id,event_type,recipient,message) VALUES (?,?,?,?,?)",
                     (recipient["id"], booking["id"], event_type, evt["to"], evt["message"])).lastrowid
    evt["notification_id"] = nid
    try:
        broker.publish(event_type, evt)
    except Exception:
        log.exception("could not publish %s (notification %s stays 'queued')", event_type, nid)
