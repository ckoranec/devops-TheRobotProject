import io
import base64
import secrets
import sqlite3
import time
import os
import logging
import hmac
import pyotp
import qrcode
from flask import Flask, redirect, render_template_string, request, session, url_for, abort, Blueprint, current_app, make_response

try:
    from .database import get_user_by_id
except ImportError:
    from database import get_user_by_id

mfa_bp = Blueprint("mfa", __name__)


  
TOTP_DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),"totp.db" 
)      
PENDING_SECONDS =300           # Time allowed to enter the code
MAX_CODE_TRIES = 5

def init_totp_db():
    conn = sqlite3.connect(TOTP_DB_PATH)
    cursor = conn.cursor()
    # Server-side tracking columns for failed attempts and lockout timers
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS totp_secrets (
            user_id INTEGER PRIMARY KEY,
            totp_secret TEXT NOT NULL,
            failed_attempts INTEGER DEFAULT 0,
            lockout_until REAL DEFAULT 0.0,
            confirmed INTEGER NOT NULL DEFAULT 0,
            last_step INTEGER NOT NULL DEFAULT 0
        )
    """)
    existing_cols = {
    row[1] for row in cursor.execute("PRAGMA table_info(totp_secrets)")
        }

    if "last_step" not in existing_cols:
        cursor.execute("ALTER TABLE totp_secrets ADD COLUMN last_step INTEGER NOT NULL DEFAULT 0")

    if "confirmed" not in existing_cols:
        cursor.execute("ALTER TABLE totp_secrets ADD COLUMN confirmed INTEGER NOT NULL DEFAULT 1")
    conn.commit()
    conn.close()

def get_totp_record(user_id):
    init_totp_db()
    conn = sqlite3.connect(TOTP_DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT totp_secret, failed_attempts, lockout_until, confirmed FROM totp_secrets WHERE user_id = ?",
        (user_id,),
    )  
    row = cursor.fetchone()
    conn.close()
    return row

def update_totp_attempts(user_id, failed_attempts, lockout_until):
    init_totp_db()
    conn = sqlite3.connect(TOTP_DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE totp_secrets 
        SET failed_attempts = ?, lockout_until = ? 
        WHERE user_id = ?
    """, (failed_attempts, lockout_until, user_id))
    conn.commit()
    conn.close()

def get_last_step(user_id):
    conn = sqlite3.connect(TOTP_DB_PATH)
    try:
        row = conn.execute(
            "SELECT last_step FROM totp_secrets WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()

def claim_step(user_id, step):
    """Atomically record a step. Returns False if it was already used."""
    conn = sqlite3.connect(TOTP_DB_PATH)
    try:
        cur = conn.execute(
            "UPDATE totp_secrets SET last_step = ? WHERE user_id = ? AND last_step < ?",
            (step, user_id, step),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()

def reset_totp_attempts(user_id):
    update_totp_attempts(user_id, 0, 0.0)

def verify_2fa(user_id, user_input_code):
    code = (user_input_code or "").strip()
    # Reject malformed input first. compare_digest raises TypeError on non-ASCII strings.
    if not (code.isascii() and code.isdigit() and len(code) == 6):
        return False

    row = get_totp_record(user_id)
    if not row or not row[0]:
        return False

    totp = pyotp.TOTP(row[0])
    now_step = int(time.time() // 30)
    last_step = get_last_step(user_id)      # fetched once, not per loop iteration

    for step in (now_step - 1, now_step, now_step + 1):
        if step <= last_step:
            continue                         # this step (or an older one) was already used
        if hmac.compare_digest(totp.at(step * 30), code):
            return claim_step(user_id, step)
    return False

def has_totp_secret(user_id):
    row = get_totp_record(user_id)
    return row is not None and row[0] != "" and row[3] == 1

def confirm_totp_secret(user_id):
    conn = sqlite3.connect(TOTP_DB_PATH)
    conn.execute("UPDATE totp_secrets SET confirmed = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def get_username_by_id(user_id):
    #Helper to fetch username from users.db by user_id
    if not user_id:
        return None
    user = get_user_by_id(user_id)
    return user[1] if user else None

def clear_totp_db():
    #Drops and re-initializes the TOTP table to clear all stored secrets
    conn = sqlite3.connect(TOTP_DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DROP TABLE IF EXISTS totp_secrets")
    conn.commit()
    conn.close()
    init_totp_db()
    print("TOTP database cleared and re-initialized.")

def remove_user_totp(user_id):
    # Removes a specific user's TOTP instance from the database
    init_totp_db()
    conn = sqlite3.connect(TOTP_DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM totp_secrets WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    print(f"TOTP instance removed for user_id: {user_id}")

def pending_expired():
    started = session.get("pending_started")
    if not isinstance(started, (int, float)):
        return True 
    return time.time() - started >= PENDING_SECONDS

def set_login_cooldown(user_id):
    init_totp_db()
    lockout_until = time.time() + 60 # 1 minute lockout
    conn = sqlite3.connect(TOTP_DB_PATH)
    try:
        # Ensure a row exists even if the user timed out during /setup-2fa before completing it
        conn.execute(
            """
            INSERT INTO totp_secrets (user_id, totp_secret, failed_attempts, lockout_until, confirmed, last_step)
            VALUES (?, '', 0, ?, 0, 0)
            ON CONFLICT(user_id) DO UPDATE SET
                lockout_until = MAX(totp_secrets.lockout_until, excluded.lockout_until)
            """,
            (user_id, lockout_until),
        )
        conn.commit()
    finally:
        conn.close()
    return lockout_until

def get_lockout_remaining(user_id):
    if not user_id:
        return 0
    row = get_totp_record(user_id)
    if not row:
        return 0
    remaining = int(row[2] - time.time())
    return max(0, remaining)

def reject_if_pending_expired():
    """Return a redirect if the pending login is missing or expired, else None."""
    if "pending_mfa_user_id" not in session:
        return abort(404)
    if pending_expired():
        timed_out_user_id = session.get("pending_mfa_user_id")
        logging.warning(f"Pending MFA expired | user_id={session.get('pending_mfa_user_id')}")
        if timed_out_user_id:
            set_login_cooldown(timed_out_user_id)
        session.clear()
        resp = make_response(render_template_string(TIMEOUT_HTML, minutes=PENDING_SECONDS // 60), 401)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    return None

@mfa_bp.route('/setup-2fa', methods=['GET', 'POST'])
def setup_2fa_page():
    if 'pending_mfa_user_id' not in session:
        return abort(404)

    blocked = reject_if_pending_expired()
    if blocked:
        return blocked

    user_id = session['pending_mfa_user_id']
    username = get_username_by_id(user_id)   # defined before any logging
    if not username:
        return abort(404)

    # Only a CONFIRMED secret blocks setup
    if has_totp_secret(user_id):
        return redirect(url_for('mfa.verify_code_page'))

    row = get_totp_record(user_id)           # may be an unconfirmed pending secret
    failed_attempts = row[1] if row else 0
    lockout_until = row[2] if row else 0.0
    current_time = time.time()

    if current_time < lockout_until:
        remaining_seconds = int(lockout_until - current_time)
        logging.warning(f"Lockout active block | setup-2fa | user_id={user_id} ({username}) | remaining_seconds={remaining_seconds}")
        return render_template_string(SETUP_HTML, qr_base64="", secret="",
                                      error=f"Too many failed attempts. Try again in {remaining_seconds}s.", locked=True)

    if lockout_until > 0 and current_time >= lockout_until:
        reset_totp_attempts(user_id)
        failed_attempts = 0
        lockout_until = 0.0
        logging.info(f"Lockout expired & reset | setup-2fa | user_id={user_id} ({username})")

    # Reuse the pending secret if there is one; only create it once
    if row and row[0]:
        secret = row[0]
    else:
        secret = pyotp.random_base32()
        init_totp_db()
        conn = sqlite3.connect(TOTP_DB_PATH)
        conn.execute(
            "INSERT OR REPLACE INTO totp_secrets (user_id, totp_secret, failed_attempts, lockout_until, confirmed) "
            "VALUES (?, ?, 0, 0.0, 0)",
            (user_id, secret),
        )
        conn.commit()
        conn.close()

    uri = pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="Robot Project")
    buffered = io.BytesIO()
    qrcode.make(uri).save(buffered, format="PNG")
    qr_base64 = base64.b64encode(buffered.getvalue()).decode("utf-8")

    if request.method == 'POST':
        user_input_code = (request.form.get('code') or "").strip()
        if verify_2fa(user_id, user_input_code):
            confirm_totp_secret(user_id)
            reset_totp_attempts(user_id)
            session.pop('pending_mfa_user_id', None)
            session['authenticated_user_id'] = user_id
            session['mfa_verified'] = True
            logging.info(f"2FA Setup verification success | user_id={user_id} ({username})")
            return redirect(url_for('staff.staff_page'))

        failed_attempts += 1
        if failed_attempts >= MAX_CODE_TRIES:
            lockout_until = time.time() + 60
            update_totp_attempts(user_id, failed_attempts, lockout_until)
            logging.error(f"LOCKOUT TRIGGERED | setup-2fa | user_id={user_id} ({username}) | failed_attempts={failed_attempts}/{MAX_CODE_TRIES} | locked_for=60s")
            return render_template_string(SETUP_HTML, qr_base64=qr_base64, secret=secret,
                                          error="Too many failed attempts. Locked out for 1 minute.", locked=True)
        update_totp_attempts(user_id, failed_attempts, lockout_until)
        remaining = MAX_CODE_TRIES - failed_attempts
        logging.warning(f"2FA Setup verification failed | user_id={user_id} ({username}) | attempt {failed_attempts} of {MAX_CODE_TRIES}")
        return render_template_string(SETUP_HTML, qr_base64=qr_base64, secret=secret,
                                      error=f"Invalid code. {remaining} attempts remaining.", locked=False)

    return render_template_string(SETUP_HTML, qr_base64=qr_base64, secret=secret, error=None, locked=False)


@mfa_bp.route('/verify-code', methods=['GET', 'POST'])
def verify_code_page():
    if 'pending_mfa_user_id' not in session:
        return abort(404)

    blocked = reject_if_pending_expired()
    if blocked:
        return blocked

    user_id = session['pending_mfa_user_id']
    if not has_totp_secret(user_id):
        return redirect(url_for('mfa.setup_2fa_page'))
    username = get_username_by_id(user_id)

    # Check server-side lockout status
    row = get_totp_record(user_id)
    failed_attempts = row[1] if row else 0
    lockout_until = row[2] if row else 0.0
    current_time = time.time()

    if current_time < lockout_until:
        remaining_seconds = int(lockout_until - current_time)
        logging.warning(f"Lockout active block | verify-code | user_id={user_id} ({username}) | remaining_seconds={remaining_seconds}")
        return render_template_string(VERIFY_HTML, error=f"Too many failed attempts. Try again in {remaining_seconds}s.", locked=True)

    if lockout_until > 0 and current_time >= lockout_until:
        reset_totp_attempts(user_id)
        failed_attempts = 0
        logging.info(f"Lockout expired & reset | verify-code | user_id={user_id} ({username})")

    if request.method == 'POST':
        user_input_code = request.form.get('code')
        
        if verify_2fa(user_id, user_input_code):
            reset_totp_attempts(user_id)
            session.pop('pending_mfa_user_id', None)
            session['authenticated_user_id'] = user_id
            session['mfa_verified'] = True
            logging.info(f"2FA verification success | user_id={user_id} ({username})")
            return redirect(url_for('staff.staff_page'))
        else:
            failed_attempts += 1
            if failed_attempts >= MAX_CODE_TRIES:
                lockout_until = time.time() + 60
                update_totp_attempts(user_id, failed_attempts, lockout_until)
                logging.error(f"LOCKOUT TRIGGERED | verify-code | user_id={user_id} ({username}) | failed_attempts={failed_attempts}/{MAX_CODE_TRIES} | locked_for=60s")
                return render_template_string(VERIFY_HTML, error="Too many failed attempts. Locked out for 1 minute.", locked=True)
            else:
                update_totp_attempts(user_id, failed_attempts, lockout_until)
                remaining = MAX_CODE_TRIES - failed_attempts
                logging.warning(f"2FA verification failed | user_id={user_id} ({username}) | attempt {failed_attempts} of {MAX_CODE_TRIES}")
                return render_template_string(VERIFY_HTML, error=f"Invalid code. {remaining} attempts remaining.", locked=False)

    return render_template_string(VERIFY_HTML, error=None, locked=False)


@mfa_bp.route('/reset-2fa', methods=['POST'])
def reset_2fa():
    # Dev-only gate. Fails closed: blocked unless Flask is running in debug mode.
    if not current_app.debug:
        logging.warning(f"Blocked 2FA reset (non-debug mode) | IP={request.remote_addr}")
        abort(403)

    # Require a fully verified session (password AND 2FA completed).
    # A password-only "pending" session must never be able to reset 2FA.
    user_id = session.get('authenticated_user_id')
    if not user_id or not session.get('mfa_verified'):
        logging.warning(f"Unauthenticated 2FA reset attempt | IP={request.remote_addr}")
        abort(403)

    username = get_username_by_id(user_id)
    if not username:
        session.clear()
        abort(404)

    remove_user_totp(user_id)

    # Downgrade to a pending session so the user must re-enroll
    session.clear()
    session['pending_mfa_user_id'] = user_id
    session['mfa_verified'] = False
    session['pending_started'] = time.time()   # only matters if you add pending_expired()

    logging.info(f"2FA reset successful | user_id={user_id} ({username}) cleared their own 2FA")
    return redirect(url_for('mfa.setup_2fa_page'))


# --- HTML & CSS TEMPLATES ---

 
SETUP_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Setup 2FA</title>
    <style>
        body { margin: 0; padding: 24px; font-family: Arial, sans-serif; background: #f3f5f7; display: flex; justify-content: center; align-items: center; min-height: 100vh; }
        main { width: 100%; max-width: 480px; padding: 32px; background: white; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.08); text-align: center; box-sizing: border-box; }
        h2 { color: #075c45; margin-top: 0; }
        p { color: #555; font-size: 14px; text-align: left; line-height: 1.5; }
        input[type="text"] { width: 100%; padding: 12px; border: 1px solid #aab5bf; border-radius: 6px; font-size: 18px; text-align: center; letter-spacing: 4px; box-sizing: border-box; }
        input:disabled { background: #eef2f6; cursor: not-allowed; }
        button { width: 100%; margin-top: 20px; padding: 12px; border: 0; border-radius: 6px; background: #075c45; color: white; font-size: 16px; font-weight: bold; cursor: pointer; }
        button:disabled { background: #aab5bf; cursor: not-allowed; }
        .error { color: #a01818; background: #fdf2f2; padding: 10px; border-radius: 6px; font-weight: bold; margin-bottom: 16px; text-align: center; }
        code { background: #eef2f6; padding: 4px 8px; border-radius: 4px; font-family: monospace; font-size: 13px; word-break: break-all; }
        .qr-container { margin: 16px 0; padding: 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; display: inline-block; }
        img { max-width: 160px; height: auto; display: block; margin: 0 auto; }
        hr { border: 0; border-top: 1px solid #d5dce2; margin: 20px 0; }
        .notice { background: #fff8e1; border: 1px solid #f0c36d; color: #6b4a00; padding: 10px; border-radius: 6px; text-align: center; }
    </style>
</head>
<body>
    <main>
        <h2>Set Up Two-Factor Authentication</h2>
        {% if secret %}
            <p><strong>Step 1:</strong> Scan this QR code with your app:</p>
            <p class="notice" role="note"><strong>Scan the QR code using Google Authenticator, NOT a QR code reader or a camera app.</strong></p>
            <div class="qr-container">
                <img src="data:image/png;base64,{{ qr_base64 }}" alt="QR Code">
            </div>
            <p style="text-align: center; font-size: 13px;">Manual Code: <code>{{ secret }}</code></p>
            <hr>
        {% endif %}
        <p><strong>Step 2:</strong> Enter the 6-digit code:</p>
        {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
        <form method="POST">
            <input type="text" name="code" placeholder="123456" maxlength="6" required autocomplete="one-time-code" {% if locked %}disabled{% endif %}>
            <button type="submit" {% if locked %}disabled{% endif %}>Verify & Complete</button>
        </form>
        {% if locked %}
            <p style="margin-top:15px; font-size:12px; text-align: center;"><a href="/setup-2fa">Refresh page</a> to check lockout status.</p>
        {% endif %}
    </main>
</body>
</html>
'''

VERIFY_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Verify Code</title>
    <style>
        body { margin: 0; padding: 24px; font-family: Arial, sans-serif; background: #f3f5f7; display: flex; justify-content: center; align-items: center; min-height: 100vh; }
        main { width: 100%; max-width: 420px; padding: 32px; background: white; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.08); text-align: center; box-sizing: border-box; }
        h2 { color: #075c45; margin-top: 0; }
        p { color: #555; font-size: 14px; margin-bottom: 20px; }
        input[type="text"] { width: 100%; padding: 12px; border: 1px solid #aab5bf; border-radius: 6px; font-size: 20px; text-align: center; letter-spacing: 4px; box-sizing: border-box; }
        input:disabled { background: #eef2f6; cursor: not-allowed; }
        button { width: 100%; margin-top: 20px; padding: 12px; border: 0; border-radius: 6px; background: #075c45; color: white; font-size: 16px; font-weight: bold; cursor: pointer; }
        button:disabled { background: #aab5bf; cursor: not-allowed; }
        .error { color: #a01818; background: #fdf2f2; padding: 10px; border-radius: 6px; font-weight: bold; margin-bottom: 16px; }
    </style>
</head>
<body>
    <main>
        <h2>Two-Factor Authentication</h2>
        <p>Enter your 6-digit authenticator code:</p>
        {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
        <form method="POST">
            <input type="text" name="code" placeholder="123456" maxlength="6" required autocomplete="one-time-code" {% if locked %}disabled{% endif %}>
            <button type="submit" {% if locked %}disabled{% endif %}>Verify</button>
        </form>
        {% if locked %}
            <p style="margin-top:15px; font-size:12px;"><a href="/verify-code">Refresh page</a> to check lockout status.</p>
        {% endif %}
    </main>
</body>
</html>
'''

TIMEOUT_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Session Timed Out</title>
    <noscript><meta http-equiv="refresh" content="5;url={{ url_for('staff.home') }}"></noscript>
</head>
<body>
    <h2>Your sign-in timed out</h2>
    <p>You did not finish two-factor authentication.
       Please sign in again.</p>
    <p><a href="{{ url_for('staff.home') }}">Return to login</a></p>
    <script>
        alert("Your sign-in timed out after {{ minutes }} minutes. Please log in again.");
        window.location.href = "{{ url_for('staff.home') }}";
    </script>
</body>
</html>
'''