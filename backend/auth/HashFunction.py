import secrets
import hashlib
import smtplib
import time
import os
from email.message import EmailMessage
from flask import Flask, render_template_string, request, redirect, url_for, session, Blueprint
import subprocess

staff_bp = Blueprint("staff", __name__)
IDLE_TIMEOUT_SECONDS = 15 * 60

otp = f"{secrets.randbelow(1_000_000):06d}"
stored_hash = hashlib.sha256(otp.encode()).hexdigest()
expiry = time.time() + 5 * 60

def verify(candidate: str, stored_hash: str, expiry: float) -> bool:
    if time.time() > expiry:
        return False
    return hashlib.sha256(candidate.encode()).hexdigest() == stored_hash

print("Stored hash:", stored_hash)

def send_otp_email(recipient, otp_code):
    # --- Change these ---
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    SENDER_EMAIL = os.environ["SENDER_EMAIL"]
    APP_PASSWORD = os.environ["EMAIL_APP_PASSWORD"]

    msg = EmailMessage()
    msg["Subject"] = "Your verification code"
    msg["From"] = SENDER_EMAIL
    msg["To"] = recipient
    msg.set_content(f"Your 6-digit code is: {otp_code}\n\nIt expires soon. Do not share it.")

    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
        server.starttls()
        server.login(SENDER_EMAIL, APP_PASSWORD)
        server.send_message(msg)
    print(f"OTP sent to {recipient}")

send_otp_email("maxx.byte.notifications@gmail.com", otp)

@staff_bp.route("/send-recovery-code", methods=["POST"])
def send_recovery_code():
   try:
        result = subprocess.run(
            ["python", "HashFunction.py"],
            capture_output=True,
            text=True,
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
        if result.returncode == 0:
            return "Recovery code sent. Check your email.", 200
        else:
            return f"Failed to send code: {result.stderr}", 500
   except Exception as e:
        return f"Error: {e}", 500