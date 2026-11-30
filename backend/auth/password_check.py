import json
from datetime import datetime, timedelta

import user.db as db                      
from seed_users import password_set_at
from webauthn import (
    generate_authentication_options,
    verify_authentication_response,
    options_to_json,
)
from webauthn.helpers.structs import UserVerificationRequirement

RP_ID = "localhost"
ORIGIN = "http://localhost:8000"
 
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
 
AUTH_OPTIONS = {
    "fingerprint",
    "face",
    "hardware token",
    "webauthn",
    "skip",
}
 
with open("rules.json") as f:
    RULES = json.load(f)["rules"]


def timeout():
    PASSWORD_LIFETIME = timedelta(days=90)
    password_set_at = datetime.now()
    return datetime.now() > password_set_at + PASSWORD_LIFETIME
 
def password_expired():
    lifetime = timedelta(days=RULES["password_lifetime_days"])
    return datetime.now() > password_set_at + lifetime


def is_password_blocked(passwd):
    passwd = passwd.lower()
    return any(blocked.lower() in passwd for blocked in BLOCKED_PASSWORDS)
 
def password_check(passwd):
    symbols = RULES["special_symbols"]
    problems = []

    if password_expired():
        problems.append("Password expired")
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

    for p in problems:
        print(p)
    return not problems


 
def webauthn_check(username):
    val = True
    # placeholder: public key + sign count saved when the user registered their device
    credential = db.get_credential(username)
 
    options = generate_authentication_options(
        rp_id=RP_ID,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    print("send this to the browser:")
    print(options_to_json(options))
    response = input("paste the browser response ")
 
    try:
        verify_authentication_response(
            credential=response,
            expected_challenge=options.challenge,
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            credential_public_key=credential["public_key"],
            credential_current_sign_count=credential["sign_count"],
            require_user_verification=True,
        )
    except Exception:
        print('WebAuthn response could not be verified')
        val = False
 
    return val
 
def check_credentials(username):
    option = input("Second factor (fingerprint, face, hardware token, webauthn, or skip): ").strip().lower()

    if option in {"fingerprint", "face", "hardware token", "webauthn"}:
        return webauthn_check(username)
    if option != "skip":
        print("Unknown option")
        return False

    return password_check(input("Password: "))

failures = {}      # username -> number of failed logins
locked_until = {}  # username -> time the lock ends


def is_locked(username):
    until = locked_until.get(username)
    if until and datetime.now() < until:
        print(f"Account locked until {until:%H:%M}")
        return True
    return False


def record_failure(username):
    failures[username] = failures.get(username, 0) + 1
    if failures[username] >= RULES["max_retries"]:
        locked_until[username] = datetime.now() + timedelta(minutes=RULES["lockout_minutes"])
        failures[username] = 0
        print(f"Too many failures. Account locked for {RULES['lockout_minutes']} minutes.")


def reset_failures(username):
    failures.pop(username, None)
    locked_until.pop(username, None)


def login():
    username = input("Username: ").strip().lower()
    if username not in STAFF:
        print("User is not staff")
        return False
    if is_locked(username):
        return False

    if check_credentials(username):
        reset_failures(username)
        return True
    record_failure(username)
    return False
 
def main():
    
    
    while True:
        if login():
            print("Access granted")
            return
        print("Access denied\n")
