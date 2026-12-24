from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import create_access_token
from app.core.users import MemoryUserRepository
from app.main import app
from tests.test_user_email_invitation import (
    configure_email_delivery,
    install_fake_smtp,
)
from tests.user_invitation_helpers import (
    complete_password_setup,
    pending_password_setup_token,
    pending_password_setup_token_by_purpose,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_login_marker_state():
    original_users = app.state.user_repository
    app.state.user_repository = MemoryUserRepository.seeded()
    app.state.store.reset()
    yield
    app.state.store.reset()
    app.state.user_repository = original_users


def admin_headers() -> dict[str, str]:
    """Issue an admin token without going through /api/auth/login."""
    settings = get_settings()
    token = create_access_token(
        {"sub": "user_admin", "username": "admin@example.com", "roles": ["admin"]},
        secret_key=settings.app_secret_key,
        expires_in_seconds=settings.access_token_expire_seconds,
    )
    return {"Authorization": f"Bearer {token}"}


def _users_by_username(headers: dict[str, str]) -> dict[str, dict]:
    response = client.get("/api/users", headers=headers, params={"page": 1, "page_size": 100})
    assert response.status_code == 200, response.text
    return {item["username"]: item for item in response.json()["data"]["items"]}


def _login_audits(subject_id: str) -> list[dict]:
    response = client.get(
        "/api/audit/events",
        headers=admin_headers(),
        params={"event_type": "auth.login.succeeded", "subject_id": subject_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


def test_login_records_last_login_at_method_and_audit():
    headers = admin_headers()
    before = _users_by_username(headers)["admin@example.com"]
    assert before["last_login_at"] is None
    assert before["last_login_method"] is None
    assert _login_audits(before["id"]) == []

    login = client.post(
        "/api/auth/login",
        json={"username": "admin@example.com", "password": "admin123"},
    )
    assert login.status_code == 200, login.text
    after = _users_by_username(headers)["admin@example.com"]
    assert after["last_login_at"] is not None
    assert after["last_login_method"] == "password"

    audits = _login_audits(before["id"])
    assert len(audits) == 1
    assert audits[0]["payload"]["login_method"] == "password"
    assert audits[0]["actor_id"] == before["id"]


def test_failed_login_does_not_update_last_login_marker():
    headers = admin_headers()
    login = client.post(
        "/api/auth/login",
        json={"username": "admin@example.com", "password": "admin123"},
    )
    assert login.status_code == 200
    first = _users_by_username(headers)["admin@example.com"]["last_login_at"]

    failed = client.post(
        "/api/auth/login",
        json={"username": "admin@example.com", "password": "wrong-password"},
    )
    assert failed.status_code == 401
    assert _users_by_username(headers)["admin@example.com"]["last_login_at"] == first
    assert len(_login_audits("user_admin")) == 1


def test_invited_user_login_marker_appears_after_password_setup(monkeypatch):
    headers = admin_headers()
    configure_email_delivery(headers)
    install_fake_smtp(monkeypatch)
    email = f"invited-{uuid4().hex[:8]}@example.com"

    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "受邀用户", "roles": ["viewer"], "username": email},
    )
    assert created.status_code == 200, created.text
    user_id = created.json()["data"]["id"]
    invited = _users_by_username(headers)[email]
    assert invited["last_login_at"] is None
    assert invited["last_login_method"] is None
    assert _login_audits(user_id) == []

    # Opening the link (validate) must not mark the user as logged in.
    raw_token = pending_password_setup_token(user_id)
    validate = client.post("/api/auth/password-setup/validate", params={"token": raw_token})
    assert validate.status_code == 200
    assert _users_by_username(headers)[email]["last_login_at"] is None

    complete = complete_password_setup(client, user_id, "StrongPass1!")
    assert complete.status_code == 200
    assert complete.json()["data"]["access_token"]

    after = _users_by_username(headers)[email]
    assert after["last_login_at"] is not None
    assert after["last_login_method"] == "password_setup"
    audits = _login_audits(user_id)
    assert len(audits) == 1
    assert audits[0]["payload"]["login_method"] == "password_setup"


def test_password_reset_completion_records_login_marker(monkeypatch):
    headers = admin_headers()
    configure_email_delivery(headers)
    install_fake_smtp(monkeypatch)
    email = f"reset-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "重置用户", "roles": ["viewer"], "username": email},
    )
    user_id = created.json()["data"]["id"]
    complete_password_setup(client, user_id, "StrongPass1!")

    reset = client.post(f"/api/users/{user_id}/reset-password", headers=headers)
    assert reset.status_code == 200, reset.text
    assert reset.json()["data"]["invitation_email_sent"] is True

    token = pending_password_setup_token_by_purpose(user_id, "password_reset")
    completed = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": "AnotherPass1!", "token": token},
    )
    assert completed.status_code == 200, completed.text
    assert _users_by_username(headers)[email]["last_login_method"] == "password_reset"
    assert _login_audits(user_id)[0]["payload"]["login_method"] == "password_reset"


def test_dingtalk_ticket_exchange_records_login_marker():
    headers = admin_headers()
    ticket = app.state.dingtalk_oauth_state_repository.create_ticket(
        expires_in_seconds=300,
        redirect="/welcome",
        user_id="user_admin",
    )
    exchanged = client.post(
        "/api/auth/dingtalk/exchange-ticket",
        json={"ticket": ticket},
    )
    assert exchanged.status_code == 200, exchanged.text
    after = _users_by_username(headers)["admin@example.com"]
    assert after["last_login_method"] == "dingtalk"
    assert after["last_login_at"] is not None
    assert _login_audits("user_admin")[0]["payload"]["login_method"] == "dingtalk"


def test_migration_defines_login_marker_columns_and_index():
    sql = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "db"
        / "migrations"
        / "138_user_login_markers.sql"
    ).read_text(encoding="utf-8")
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at timestamptz" in sql
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_method text" in sql
    assert "idx_users_last_login_at" in sql
