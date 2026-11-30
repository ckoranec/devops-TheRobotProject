# Tests for staff logins

import pytest
from flask import Flask, appcontext_tearing_down

from backend.auth.staff_login import staff_bp

@pytest.fixture

def client():
    # Makes a Flask application for testing purposes
    app = Flask(__name__)

    app.config["SECRET_KEY"] = "test-only-secret-key"

    app.register_blueprint(staff_bp)

    # Provides a temp MFA destination for testing redirects
    app.add_url_rule(
        "/verify-code",
        endpoint="mfa.verify_code_page",
        view_func=lambda: "Test MFA Page"

    )

    with app.test_client() as client:
        yield client

def test_login_unknown_username(client, monkeypatch):
    # Tests a database lookup without a matching user
    monkeypatch.setattr(
        "backend.auth.staff_login.get_user_by_username",
        lambda username: None
    )

    response = client.post(
        "/login",
        data={
            "username": "not_a_real_user",
            "password": "UtterNonsense123"
        }
    )

    # Confirm login is not allowed
    assert response.status_code == 401

    assert b"Invalid username or password." in response.data

def test_login_wrong_password(client, monkeypatch):
    # Fake a valid staff account
    monkeypatch.setattr(
        "backend.auth.staff_login.get_user_by_username",
        lambda username: (1, "staff_test", "fake_hash")
    )

    # Simulate password verification failing
    monkeypatch.setattr(
        "backend.auth.staff_login.verify_password",
        lambda stored_hash, password: False
    )

    # Attempt login with a fake password
    response = client.post(
        "/login",
        data={
            "username": "staff_test",
            "password": "WrongPassword123!"
        }
    )

    # Confirm login is denied
    assert response.status_code == 401
    assert b"Invalid username or password." in response.data

def test_login_success_redirects_to_mfa(client, monkeypatch):

    # Simulate an existing staff account
    monkeypatch.setattr(
        "backend.auth.staff_login.get_user_by_username",
        lambda username: (1, "staff_test", "fake_hash")
    )
    # Simulate a correct password
    monkeypatch.setattr(
        "backend.auth.staff_login.verify_password",
        lambda stored_hash, password: True
    )

    # Submit valid credentials
    response = client.post(
        "/login",
        data={
            "username": "staff_test",
            "password": "CorrectPassword123!"
        }
    )

    # Confirm that Flask redirects the user to MFA
    assert response.status_code == 302

    # Confirm that the staff member is pending MFA
    with client.session_transaction() as session:
        assert session["pending_mfa_user_id"] == 1
        assert session["mfa_verified"] is False
        