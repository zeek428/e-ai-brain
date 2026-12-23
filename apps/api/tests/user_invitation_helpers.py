"""Test helpers for the email-based password setup flow."""

from __future__ import annotations

from typing import Any

from app.main import app


def pending_password_setup_token(user_id: str) -> str:
    repository = app.state.password_setup_token_repository
    tokens = getattr(repository, "tokens", {})
    raw_token = next(
        (
            token
            for token, payload in tokens.items()
            if payload.get("user_id") == user_id and payload.get("consumed_at") is None
        ),
        None,
    )
    assert raw_token is not None, f"no pending password setup token for {user_id}"
    return raw_token


def pending_password_setup_token_by_purpose(user_id: str, purpose: str) -> str:
    repository = app.state.password_setup_token_repository
    tokens = getattr(repository, "tokens", {})
    raw_token = next(
        (
            token
            for token, payload in tokens.items()
            if payload.get("user_id") == user_id
            and payload.get("purpose") == purpose
            and payload.get("consumed_at") is None
        ),
        None,
    )
    assert raw_token is not None, f"no pending {purpose} token for {user_id}"
    return raw_token


def complete_password_setup(client: Any, user_id: str, password: str) -> Any:
    """Finish the emailed password-setup flow for a freshly created test user."""
    raw_token = pending_password_setup_token(user_id)
    response = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": password, "token": raw_token},
    )
    assert response.status_code == 200, response.text
    return response
