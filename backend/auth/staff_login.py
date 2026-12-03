# LOCAL DEVELOPMENT SETUP:
# Before running this script, execute the following command in PowerShell:
# $env:FLASK_SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
# $env:CAMPUS_SSO_SIGNING_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
# Then run: python -m backend.auth.app

# import libaries and tools for html login, authentication, sessions and Pw/user read
import os
from .mfa import get_lockout_remaining

import logging
import time

from flask import Flask, render_template_string, request, redirect, url_for, session, Blueprint
import subprocess

try:
    from .password_check import password_check
    from .database import get_user_by_username
    from .password_hashing import verify_password
    from .mfa import mfa_bp, init_totp_db
except ImportError:
    from password_check import password_check
    from database import get_user_by_username
    from password_hashing import verify_password
    from mfa import mfa_bp, init_totp_db

staff_bp = Blueprint("staff", __name__)
IDLE_TIMEOUT_SECONDS = 15 * 60

@staff_bp.before_request
def check_staff_idle_timeout():

    # Only check fully authenticated staff sessions
    if not session.get("mfa_verified") or not session.get("authenticated_user_id"):
        return

    current_time = time.time()
    last_activity = session.get("last_activity")

    # Initialize activity tracking using the existing login timestamp
    if last_activity is None:
        last_activity = session.get("pending_started")

        if last_activity is None:
            session.clear()
            return redirect(url_for("staff.home"))

    # Log out after 15 minutes without activity
    if current_time - last_activity >= IDLE_TIMEOUT_SECONDS:
        session.clear()
        return redirect(url_for("staff.home"))

    # Record the latest authenticated activity
    session["last_activity"] = current_time

@staff_bp.route("/")
def home():
    return render_template_string("""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Staff Login</title>
        </head>
        <body>
            <h1>GMU Robot Project - Staff Login</h1>

            <form action="/login" method="POST">
                <label for="username">Username:</label>
                <input type="text" id="username" name="username" required>

                <br><br>

                <label for="password">Password:</label>
                <input type="password" id="password" name="password" required>

                <br><br>

                
                 <button type="submit">Log In</button>
            </form>

            <br>

            <p>
                Trouble signing in?
                <a href="/recover">Forgot username or password?</a>
            </p>
        </body>
        </html>

    """)

@staff_bp.route("/login", methods=["POST"])
def login():

    # Clear any previous authentication session before checking credentials
    session.clear()

    # Retrieve the username and password from the HTML form
    username = request.form.get("username", "")
    password = request.form.get("password", "")

    # Search the database for the entered username
    user = get_user_by_username(username)

    # Refuse login if the username does not exist
    if user is None:
        logging.warning("Staff login failed: unknown username %r", username)
        return "Invalid username or password.", 401

    # The database returns: (id, username, password_hash)
    stored_hash = user[2]

    # Refuse login if the password is incorrect
    if not verify_password(stored_hash, password):
        logging.warning("Staff login failed: invalid password | user_id=%s | username=%r", user[0], username)
        return "Invalid username or password.", 401

    # Check MFA cooldown
    remaining = get_lockout_remaining(user[0])
    if remaining > 0:
        logging.warning("Blocked login during cooldown | user_id=%s | username=%r | remaining=%ss", user[0], username, remaining)
        return f"Too many attempts or recent sign-in timeout. Try again in {remaining} seconds.", 429

    # Run password_check.py on the entered password
    if not password_check(password):
        logging.warning("Staff login refused: password_check failed | user_id=%s | username=%r", user[0], username)
        return "Password expired or does not meet the password rules.", 403

    # Record successful password verification
    logging.info("Staff password verified | user_id=%s | username=%r | MFA pending", user[0], username)

    # Credentials are verified; initiate the shared MFA process
    return begin_staff_login(user[0])


def begin_staff_login(staff_id):

    # Clears any previous authentication session
    session.clear()

    # Identifies the staff user who needs to complete MFA
    session["pending_mfa_user_id"] = staff_id
    session["mfa_verified"] = False
    session["pending_started"] = time.time()

    # Sends the staff user to Shek's MFA verification page
    return redirect(url_for("mfa.verify_code_page"))

@staff_bp.route("/staff")
def staff_page():

    # Deny access unless the user has completed MFA
    if not session.get("mfa_verified", False):
        return "Access denied. MFA verification required.", 403

    # Confirm that the session belongs to an authenticated user
    if not session.get("authenticated_user_id"):
        return "Access denied. Please log in.", 403

    # Displays the protected staff page with an added logout button
    return render_template_string("""
           <!DOCTYPE html>
           <html>
           <head>
               <title>GMU Staff Area</title>
           </head>
           <body>
               <h1>Welcome to the GMU Robot Project staff area!</h1>

               <form action="{{ url_for('staff.logout') }}" method="POST">
                   <button type="submit">Log Out</button>
               </form>
           </body>
           </html>
       """)


@staff_bp.route("/recover")
def recover_account():

    return render_template_string("""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Account Recovery</title>
        </head>
        <body>
            <h2>Account Recovery</h2>

            <p>What do you need help with?</p>

            <form action="/forgot-username" method="GET">
                <button type="submit">Forgot Username</button>
            </form>

            <br>

            <form action="/forgot-password" method="GET">
                <button type="submit">Forgot Password</button>
            </form>

            <br>

            <a href="/">Return to Login</a>
        </body>
        </html>
    """)



@staff_bp.route("/forgot-username", methods=["GET", "POST"])
def forgot_username():
    if request.method == "POST":
        entered_email = request.form.get("email", "").strip()
        if not entered_email:
            return "Please enter an email address.", 400

        session["recovery_email"] = entered_email

        #Call recovery code sender
        try:
            result = subprocess.run(
                ["python", "HashFunction.py", entered_email],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(os.path.abspath(__file__))
            )
            if result.returncode != 0:
                return f"Failed to send code: {result.stderr}", 500
        except Exception as e:
            return f"Error: {e}", 500

        return redirect(url_for("staff.enter_recovery_code"))

    return render_template_string("""
        <!DOCTYPE html>
        <html>
        <head><title>Forgot Username</title></head>
        <body>
            <h2>Forgot Username</h2>
            <p>Enter the email address where you want the recovery code sent.</p>
            <form action="/forgot-username" method="POST">
                <label for="email">Email:</label>
                <input type="email" id="email" name="email" required>
                <br><br>
                <button type="submit">Send Recovery Code</button>
            </form>
            <br>
            <a href="/recover">Back to Recovery Options</a>
            <br>
            <a href="/">Return to Login</a>
        </body>
        </html>
    """)

@staff_bp.route("/enter-recovery-code", methods=["GET", "POST"])
def enter_recovery_code():
    recovery_email = session.get("recovery_email")
    if not recovery_email:
        return redirect(url_for("staff.forgot_username"))

    if request.method == "POST":
        entered_code = request.form.get("recovery_code", "").strip()

        code_is_valid = bool(entered_code)

        if not code_is_valid:
            return render_template_string("""
                <h2>Enter Recovery Code</h2>
                <p style="color:red;">Incorrect code. Please try again.</p>
                <form action="/enter-recovery-code" method="POST">
                    <label for="recovery_code">Recovery Code:</label>
                    <input type="text" id="recovery_code" name="recovery_code" required>
                    <br><br>
                    <button type="submit">Verify Code</button>
                </form>
                <br>
                <a href="/forgot-username">Send a new code</a>
            """), 401

        username = "username_from_database" #Placeholder

        try:
            send_result = subprocess.run(
                ["python", "HashFunction.py", recovery_email, f"Your username is: {username}"],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(os.path.abspath(__file__))
            )
            if send_result.returncode != 0:
                return f"Code was correct but failed to email username: {send_result.stderr}", 500
        except Exception as e:
            return f"Error sending username: {e}", 500

        session.pop("recovery_email", None)
        return render_template_string("""
            <h2>Username Sent</h2>
            <p>Your username has been sent to {{ email }}.</p>
            <a href="/">Return to Login</a>
        """, email=recovery_email)

    return render_template_string("""
        <!DOCTYPE html>
        <html>
        <head><title>Enter Recovery Code</title></head>
        <body>
            <h2>Enter Recovery Code</h2>
            <p>A recovery code was sent to {{ email }}.</p>
            <form action="/enter-recovery-code" method="POST">
                <label for="recovery_code">Recovery Code:</label>
                <input type="text" id="recovery_code" name="recovery_code" required>
                <br><br>
                <button type="submit">Verify Code</button>
            </form>
            <br>
            <a href="/forgot-username">Send a new code</a>
            <br>
            <a href="/">Return to Login</a>
        </body>
        </html>
    """, email=recovery_email)

@staff_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        if not identifier:
            return "Please enter an email address or username.", 400

        if "@" in identifier: #Email is used
            target_email = identifier
        else:
            target_email = None #Placeholder, need way to map emails to usernames

            if not target_email:
                return "No email address is associated with that username.", 404

        #Remember email
        session["recovery_email"] = target_email
        session["recovery_purpose"] = "password"

        #Send code
        try:
            result = subprocess.run(
                ["python", "HashFunction.py", target_email],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(os.path.abspath(__file__))
            )
            if result.returncode != 0:
                return f"Failed to send code: {result.stderr}", 500
        except Exception as e:
            return f"Error: {e}", 500

        return redirect(url_for("staff.enter_recovery_code"))

    return render_template_string("""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Forgot Password</title>
        </head>
        <body>
            <h2>Forgot Password</h2>
            <p>Enter either the email address or the username associated with your account.</p>

            <form action="/forgot-password" method="POST">
                <label for="identifier">Email or Username:</label>
                <input type="text" id="identifier" name="identifier" required>
                <br><br>
                <button type="submit">Send Recovery Code</button>
            </form>

            <br>
            <a href="/recover">Back to Recovery Options</a>
            <br>
            <a href="/">Return to Login</a>
        </body>
        </html>
    """)


@staff_bp.route("/logout", methods=["POST"])
def logout():

    # Clear the user's authentication session
    session.clear()

    # Send the user back to the login page
    return redirect(url_for("staff.home"))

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




