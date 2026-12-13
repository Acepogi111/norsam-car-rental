import os
import smtplib
from email.mime.text import MIMEText

def send_late_email(to_email, customer_name, car_name, due_date):
    sender = os.environ.get("EMAIL_SENDER")
    password = os.environ.get("EMAIL_APP_PASSWORD")

    if not sender or not password:
        print("Email not configured - skipping real send")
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

    # Gmail SMTP
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.send_message(msg)

    print(f"Late email sent to {to_email}")
    return True