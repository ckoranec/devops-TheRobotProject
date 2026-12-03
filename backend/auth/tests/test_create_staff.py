# Tests for creating staff accounts (Create Staff Accounts card)

import sqlite3

import pytest
from flask import Flask

from backend.auth import database
from backend.auth.password_hashing import verify_password
from backend.auth.staff_login import staff_bp


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    # Use a throwaway database so the real users.db is never touched
    db_path = tmp_path / "users_test.db"
    monkeypatch.setattr(database, "DB_FILE", str(db_path))

    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)
    return db_path


def test_create_staff_user_stores_hash_not_password(temp_db):
    assert database.create_staff_user("new_staff", "Start-Pass-2026!") == "created"

    user = database.get_user_by_username("new_staff")
    assert user is not None
    assert user[2] != "Start-Pass-2026!"
    assert verify_password(user[2], "Start-Pass-2026!")


def test_duplicate_username_is_refused_and_unchanged(temp_db):
    database.create_staff_user("new_staff", "First-Pass-2026!")
    original_hash = database.get_user_by_username("new_staff")[2]

    assert database.create_staff_user("new_staff", "Second-Pass-2026!") == "exists"
    assert database.get_user_by_username("new_staff")[2] == original_hash


def test_blank_username_or_password_is_refused(temp_db):
    assert database.create_staff_user("   ", "Start-Pass-2026!") == "invalid"
    assert database.create_staff_user("new_staff", "") == "invalid"
    assert database.get_user_by_username("new_staff") is None


def test_new_staff_can_log_in_and_is_sent_to_mfa(temp_db, monkeypatch):
    database.create_staff_user("new_staff", "Start-Pass-2026!")

    # Skip the MFA lockout lookup so this test never reads the real totp.db
    monkeypatch.setattr("backend.auth.staff_login.get_lockout_remaining", lambda user_id: 0)

    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test-only-secret-key"
    app.register_blueprint(staff_bp)
    app.add_url_rule("/verify-code", endpoint="mfa.verify_code_page", view_func=lambda: "MFA")

    with app.test_client() as client:
        response = client.post("/login", data={"username": "new_staff", "password": "Start-Pass-2026!"})
        assert response.status_code == 302

        with client.session_transaction() as session:
            assert session["pending_mfa_user_id"] == database.get_user_by_username("new_staff")[0]
            assert session["mfa_verified"] is False
