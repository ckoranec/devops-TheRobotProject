import json
import logging
import os
import threading
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(_HERE, "rules.json")

DEFAULT_RULES = {
    "min_length": 8,
    "max_length": 64,
    "special_symbols": "!@#$%^&*",
    "password_lifetime_days": 90,
    "max_retries": 5,
    "lockout_minutes": 15,
}


def _load_rules(path=RULES_PATH):
    rules = dict(DEFAULT_RULES)
    try:
        with open(path) as f:
            rules.update(json.load(f)["rules"])
    except FileNotFoundError:
        logging.warning("rules.json not found at %s; using default password rules", path)
    return rules


RULES = _load_rules()

BLOCKED_PASSWORDS = {
    "Password#1",
    "Password@123",
    "Admin$2026",
    "12345678Ab#",
    "Qwerty#9",
    "LetMeIn@7",
    "Welcome1$",
    "Demo%2026",
    "AbcPassword@123",
    "NoPasswordNeeded#1",
    "123Abc$",
}

STAFF = {
    "jkertgate",
    "cbowie",
    "dnoyes",
    "apoudyal",
    "smoskowitz",
    "cwood",
    "rob",
}



def is_staff(username):
    return username.strip().lower() in STAFF



def is_password_blocked(passwd):
    passwd = passwd.lower()
    return any(blocked.lower() in passwd for blocked in BLOCKED_PASSWORDS)


def password_problems(passwd):
    symbols = RULES["special_symbols"]
    problems = []

    if is_password_blocked(passwd):
        problems.append("Password is too common")
    if len(passwd) < RULES["min_length"]:
        problems.append(f"Length should be at least {RULES['min_length']}")
    if len(passwd) > RULES["max_length"]:
        problems.append(f"Length should not be greater than {RULES['max_length']}")
    if not any(c.isdigit() for c in passwd):
        problems.append("Password should have at least one number")
    if not any(c.isupper() for c in passwd):
        problems.append("Password should have at least one uppercase letter")
    if not any(c.islower() for c in passwd):
        problems.append("Password should have at least one lowercase letter")
    if not any(c in symbols for c in passwd):
        problems.append(f"Password should have at least one of {symbols}")

    return problems


def password_check(passwd):
    return not password_problems(passwd)


def password_expired(password_set_at, now=None):

    if password_set_at is None:
        return False
    if isinstance(password_set_at, (int, float)):
        password_set_at = datetime.fromtimestamp(password_set_at)
    elif isinstance(password_set_at, str):
        password_set_at = datetime.fromisoformat(password_set_at)

    lifetime = timedelta(days=RULES["password_lifetime_days"])
    return (now or datetime.now()) > password_set_at + lifetime



_lock = threading.Lock()
_failures = {}      # username -> failed attempts since last success/lock
_locked_until = {}  # username -> datetime the lock ends


def lockout_remaining(username):
    with _lock:
        until = _locked_until.get(username)
        if until is None:
            return 0
        remaining = int((until - datetime.now()).total_seconds())
        if remaining <= 0:
            _locked_until.pop(username, None)
            return 0
        return remaining


def record_failure(username):
    with _lock:
        _failures[username] = _failures.get(username, 0) + 1
        if _failures[username] >= RULES["max_retries"]:
            _locked_until[username] = datetime.now() + timedelta(minutes=RULES["lockout_minutes"])
            _failures[username] = 0
            return True
        return False


def reset_failures(username):
    with _lock:
        _failures.pop(username, None)
        _locked_until.pop(username, None)



RP_ID = os.environ.get("WEBAUTHN_RP_ID", "localhost")
ORIGIN = os.environ.get("WEBAUTHN_ORIGIN", "http://localhost:5000")


def start_webauthn():
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers.structs import UserVerificationRequirement

    options = generate_authentication_options(
        rp_id=RP_ID,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return options_to_json(options), options.challenge


def finish_webauthn(username, response_json, expected_challenge):
    from webauthn import verify_authentication_response
    from backend.user import db  # placeholder: stores public key + sign count

    credential = db.get_credential(username)
    try:
        verify_authentication_response(
            credential=response_json,
            expected_challenge=expected_challenge,
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            credential_public_key=credential["public_key"],
            credential_current_sign_count=credential["sign_count"],
            require_user_verification=True,
        )
        # TODO: save the returned new_sign_count back to the db
    except Exception:
        logging.warning("WebAuthn response could not be verified | username=%r", username)
        return False
    return True



def main():
    print("Password policy checker (Ctrl+C to quit)")
    while True:
        problems = password_problems(input("Password: "))
        if problems:
            for p in problems:
                print(" -", p)
        else:
            print("OK")

