"""
Integration tests for the auth flow: register -> login -> verify-otp -> me.

SMTP is unconfigured in the test environment (see conftest.py), so
issue_login_otp() can't actually send mail and falls back to returning the
OTP directly in the response body (dev_otp) -- exactly the same path a real
local/dev deployment takes when SMTP isn't set up, so testing against it is
representative, not a workaround.
"""

import uuid

import pytest


def _unique_user():
    suffix = uuid.uuid4().hex[:10]
    return {
        "username": f"user_{suffix}",
        "email": f"user_{suffix}@example.com",
        "password": "StrongPass123",
    }


@pytest.fixture()
def registered_user(client):
    user = _unique_user()
    resp = client.post("/auth/register", json=user)
    assert resp.status_code == 201, resp.get_json()
    return user


def test_register_creates_user(client):
    user = _unique_user()
    resp = client.post("/auth/register", json=user)
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["username"] == user["username"]
    assert body["email"] == user["email"]


def test_register_rejects_duplicate_username_or_email(client, registered_user):
    resp = client.post("/auth/register", json=registered_user)
    assert resp.status_code == 409


def test_register_rejects_invalid_email(client):
    user = _unique_user()
    user["email"] = "not-an-email"
    resp = client.post("/auth/register", json=user)
    assert resp.status_code == 400


def test_register_rejects_short_password(client):
    user = _unique_user()
    user["password"] = "short"
    resp = client.post("/auth/register", json=user)
    assert resp.status_code == 400


def test_login_with_wrong_password_is_rejected(client, registered_user):
    resp = client.post(
        "/auth/login",
        json={"identifier": registered_user["username"], "password": "wrong-password"},
    )
    assert resp.status_code == 401


def test_login_issues_otp(client, registered_user):
    resp = client.post(
        "/auth/login",
        json={"identifier": registered_user["username"], "password": registered_user["password"]},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["email"] == registered_user["email"]
    assert "dev_otp" in body, "expected dev_otp since SMTP is unconfigured in tests"


def test_full_login_otp_flow_issues_bearer_token(client, registered_user):
    login_resp = client.post(
        "/auth/login",
        json={"identifier": registered_user["username"], "password": registered_user["password"]},
    )
    otp = login_resp.get_json()["dev_otp"]

    verify_resp = client.post(
        "/auth/verify-otp",
        json={"email": registered_user["email"], "otp": otp},
    )
    assert verify_resp.status_code == 200
    verify_body = verify_resp.get_json()
    assert verify_body["token_type"] == "Bearer"
    token = verify_body["access_token"]

    me_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.get_json()["auth_mode"] == "bearer"
    assert me_resp.get_json()["user"]["email"] == registered_user["email"]


def test_verify_otp_rejects_wrong_code(client, registered_user):
    client.post(
        "/auth/login",
        json={"identifier": registered_user["username"], "password": registered_user["password"]},
    )
    resp = client.post(
        "/auth/verify-otp",
        json={"email": registered_user["email"], "otp": "000000"},
    )
    assert resp.status_code in (401, 404)


def test_me_without_credentials_is_unauthorized(client):
    resp = client.get("/auth/me")
    assert resp.status_code == 401


def test_me_with_api_key_reports_api_key_auth_mode(client, api_headers):
    resp = client.get("/auth/me", headers=api_headers)
    assert resp.status_code == 200
    assert resp.get_json()["auth_mode"] == "api_key"
