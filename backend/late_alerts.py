import os
import smtplib
import datetime as dt
from email.mime.text import MIMEText

def send_late_email(to_email, customer_name, car_name, due_date):
    sender = os.environ.get("EMAIL_SENDER")
    password = os.environ.get("EMAIL_APP_PASSWORD")

    if not sender or not password:
        print("Email not configured - skipping real send")
        return False

    if not to_email or "@" not in to_email:
        print(f"No valid Gmail for {customer_name}")
        return False

    subject = f"NORSAM: {car_name} is LATE - due {due_date}"
    body = f"""Hi {customer_name},

Your rental {car_name} was due on {due_date} and is still not returned.

Please return the car or contact the admin as soon as possible.
A late fee may apply.

Thank you,
NORSAM Car Rental
Catarman, N. Samar
"""

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.send_message(msg)

    print(f"Late email SENT to {to_email}")
    return True

def check_late_bookings(db):
    today = dt.date.today().isoformat()

    rows = db.execute("""
        SELECT b.id AS booking_id, b.user_id, b.car_id, b.end_date,
               u.email AS user_email, u.full_name AS customer_name,
               c.name AS car_name
        FROM bookings b
        JOIN users u ON u.id = b.user_id
        JOIN cars c ON c.id = b.car_id
        WHERE b.status = 'active'
          AND b.end_date < %s
          AND b.late_alert_sent = 0
    """, (today,)).fetchall()

    sent_count = 0
    for r in rows:
        db.execute(
            "INSERT INTO notifications(user_id, booking_id, event_type, channel, recipient, message, status) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (r["user_id"], r["booking_id"], "late_return", "email",
             r["user_email"],
             f"Your rental {r['car_name']} was due {r['end_date']} and is still not returned.",
             "queued")
        )

        sent = send_late_email(
            r["user_email"],
            r["customer_name"],
            r["car_name"],
            r["end_date"]
        )

        if sent:
            db.execute(
                "UPDATE notifications SET status='sent', sent_at=NOW() WHERE booking_id=%s AND event_type='late_return'",
                (r["booking_id"],)
            )
            sent_count += 1
        else:
            db.execute(
                "UPDATE notifications SET status='failed' WHERE booking_id=%s AND event_type='late_return'",
                (r["booking_id"],)
            )

        db.execute("UPDATE bookings SET late_alert_sent=1 WHERE id=%s", (r["booking_id"],))

    return sent_count