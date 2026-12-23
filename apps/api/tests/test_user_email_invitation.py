from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.users import MemoryUserRepository
from app.main import app
from tests.user_invitation_helpers import complete_password_setup, pending_password_setup_token

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_invitation_state():
    original_users = app.state.user_repository
    app.state.user_repository = MemoryUserRepository.seeded()
    app.state.store.reset()
    yield
    app.state.store.reset()
    app.state.user_repository = original_users


def auth_headers(username: str = "admin@example.com", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def configure_email_delivery(headers: dict[str, str]) -> None:
    updated = client.patch(
        "/api/system/settings",
        headers=headers,
        json={
            "high_risk_confirmation": {"confirmed": True, "reason": "测试邮件邀请"},
            "email_delivery": {
                "default_from": "noreply@example.com",
                "enabled": True,
                "sender_email": "noreply@example.com",
                "smtp_host": "smtp.example.com",
                "smtp_password": "smtp-secret",
                "smtp_port": 465,
                "smtp_tls": "ssl",
                "smtp_username": "noreply@example.com",
            },
        },
    )
    assert updated.status_code == 200, updated.text


def install_fake_smtp(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    sent: list[dict[str, object]] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            self.host = host

        def __enter__(self) -> FakeSMTP:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def login(self, username: str, password: str) -> None:
            return None

        def send_message(self, message: object) -> None:
            plain_part = message.get_body(preferencelist=("plain",))
            html_part = message.get_body(preferencelist=("html",))
            sent.append(
                {
                    "body": plain_part.get_content() if plain_part else message.get_content(),
                    "html_body": html_part.get_content() if html_part else "",
                    "subject": message["Subject"],
                    "to": message["To"],
                }
            )

    monkeypatch.setattr("app.services.system_settings.smtplib.SMTP_SSL", FakeSMTP)
    return sent


def test_create_user_rejects_non_email_login_account():
    headers = auth_headers()
    response = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "非邮箱账号", "roles": ["viewer"], "username": "tester"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_create_user_rejects_admin_defined_password():
    headers = auth_headers()
    response = client.post(
        "/api/users",
        headers=headers,
        json={
            "display_name": "后台设密码",
            "password": "secret123",
            "roles": ["viewer"],
            "username": f"password-{uuid4().hex[:8]}@example.com",
        },
    )
    assert response.status_code == 400
    assert "密码" in response.json()["detail"]["message"]


def test_patch_user_rejects_admin_password_reset():
    headers = auth_headers()
    created = client.post(
        "/api/users",
        headers=headers,
        json={
            "display_name": "不能后台改密",
            "roles": ["viewer"],
            "username": f"patch-{uuid4().hex[:8]}@example.com",
        },
    ).json()["data"]
    response = client.patch(
        f"/api/users/{created['id']}",
        headers=headers,
        json={"password": "new-secret"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_create_user_sends_password_setup_email_and_user_sets_password(monkeypatch):
    headers = auth_headers()
    configure_email_delivery(headers)
    sent = install_fake_smtp(monkeypatch)
    email = f"invitee-{uuid4().hex[:8]}@example.com"

    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "新同事", "roles": ["viewer"], "username": email},
    )
    assert created.status_code == 200, created.text
    payload = created.json()["data"]
    assert payload["username"] == email
    assert payload["local_password_configured"] is False
    assert payload["invitation_email_sent"] is True
    assert len(sent) == 1
    assert sent[0]["to"] == email
    assert "设置登录密码" in str(sent[0]["subject"])
    assert "/set-password?token=" in str(sent[0]["body"])
    # The HTML part must render the link as a real anchor so mail clients can click it.
    html_body = str(sent[0]["html_body"])
    assert "<a href=\"" in html_body
    assert "/set-password?token=" in html_body
    assert ">设置登录密码</a>" in html_body

    # Password login stays disabled until the invited user finishes setup.
    blocked = client.post("/api/auth/login", json={"username": email, "password": "anything"})
    assert blocked.status_code in {401, 403}
    assert blocked.json()["detail"]["code"] in {"PASSWORD_LOGIN_DISABLED", "INVALID_CREDENTIALS"}

    raw_token = pending_password_setup_token(payload["id"])
    completed = complete_password_setup(client, payload["id"], "NewUser@Secret1")
    assert completed.json()["data"]["user"]["local_password_configured"] is True

    login = client.post(
        "/api/auth/login",
        json={"username": email, "password": "NewUser@Secret1"},
    )
    assert login.status_code == 200

    # Token is single-use.
    reused = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": "AnotherSecret@2", "token": raw_token},
    )
    assert reused.status_code == 401
    assert reused.json()["detail"]["code"] == "PASSWORD_SETUP_TOKEN_INVALID"


def test_create_user_reports_invitation_email_failure_when_smtp_not_configured():
    headers = auth_headers()
    email = f"no-smtp-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "无邮件配置", "roles": ["viewer"], "username": email},
    )
    assert created.status_code == 200, created.text
    payload = created.json()["data"]
    assert payload["invitation_email_sent"] is False
    assert payload["invitation_email_error"]


def test_resend_invitation_replaces_previous_token_and_rejects_configured_user(monkeypatch):
    headers = auth_headers()
    configure_email_delivery(headers)
    sent = install_fake_smtp(monkeypatch)
    email = f"resend-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "重发邀请", "roles": ["viewer"], "username": email},
    ).json()["data"]
    first_token = pending_password_setup_token(created["id"])

    resent = client.post(f"/api/users/{created['id']}/resend-invitation", headers=headers)
    assert resent.status_code == 200, resent.text
    assert resent.json()["data"]["invitation_email_sent"] is True
    assert len(sent) == 2
    second_token = pending_password_setup_token(created["id"])
    assert second_token != first_token

    # The earlier link is no longer valid after a fresh invitation.
    stale = client.post(
        "/api/auth/password-setup/validate",
        params={"token": first_token},
    )
    assert stale.status_code == 401

    complete_password_setup(client, created["id"], "ResetUser@Secret1")
    already_configured = client.post(
        f"/api/users/{created['id']}/resend-invitation",
        headers=headers,
    )
    assert already_configured.status_code == 409
    assert already_configured.json()["detail"]["code"] == "PASSWORD_ALREADY_CONFIGURED"


def test_admin_can_reset_password_for_configured_user_and_old_password_works_until_completed(
    monkeypatch,
):
    from tests.user_invitation_helpers import pending_password_setup_token_by_purpose

    headers = auth_headers()
    configure_email_delivery(headers)
    sent = install_fake_smtp(monkeypatch)
    email = f"forgot-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "忘记密码", "roles": ["viewer"], "username": email},
    ).json()["data"]
    complete_password_setup(client, created["id"], "BeforeForgot@1")
    before = client.post(
        "/api/auth/login",
        json={"username": email, "password": "BeforeForgot@1"},
    )
    assert before.status_code == 200

    mails_before = len(sent)
    reset = client.post(f"/api/users/{created['id']}/reset-password", headers=headers)
    assert reset.status_code == 200, reset.text
    reset_payload = reset.json()["data"]
    assert reset_payload["invitation_email_sent"] is True
    assert reset_payload["password_reset_requested"] is True
    assert len(sent) == mails_before + 1
    assert sent[-1]["to"] == email
    assert "重置登录密码" in str(sent[-1]["subject"])
    assert "/set-password?token=" in str(sent[-1]["body"])
    html_body = str(sent[-1]["html_body"])
    assert 'href=' in html_body and "重置登录密码</a>" in html_body

    # Old password keeps working until the reset link is actually completed.
    still_old = client.post(
        "/api/auth/login",
        json={"username": email, "password": "BeforeForgot@1"},
    )
    assert still_old.status_code == 200

    reset_token = pending_password_setup_token_by_purpose(created["id"], "password_reset")
    validated = client.post("/api/auth/password-setup/validate", params={"token": reset_token})
    assert validated.status_code == 200
    assert validated.json()["data"]["purpose"] == "password_reset"

    completed = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": "AfterForgot@2", "token": reset_token},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["data"]["user"]["local_password_configured"] is True

    old_login = client.post(
        "/api/auth/login",
        json={"username": email, "password": "BeforeForgot@1"},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/auth/login",
        json={"username": email, "password": "AfterForgot@2"},
    )
    assert new_login.status_code == 200

    # Reset token is single-use.
    reused = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": "AnotherReset@3", "token": reset_token},
    )
    assert reused.status_code == 401


def test_reset_password_requires_email_login_account_and_permission():
    headers = auth_headers()
    users = app.state.user_repository.users
    users["legacy-user"] = {
        "display_name": "Legacy User",
        "id": "user_legacy_reset",
        "password_hash": "x",
        "password_login_enabled": True,
        "roles": ["viewer"],
        "status": "active",
        "username": "legacy-user",
    }
    non_email = client.post("/api/users/user_legacy_reset/reset-password", headers=headers)
    assert non_email.status_code == 400
    assert non_email.json()["detail"]["code"] == "VALIDATION_ERROR"

    viewer_headers = auth_headers("reviewer@example.com", "reviewer123")
    denied = client.post("/api/users/user_admin/reset-password", headers=viewer_headers)
    assert denied.status_code == 403


def test_password_setup_rejects_weak_password_without_consuming_token(monkeypatch):
    headers = auth_headers()
    configure_email_delivery(headers)
    install_fake_smtp(monkeypatch)
    email = f"weak-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "弱密码", "roles": ["viewer"], "username": email},
    ).json()["data"]
    raw_token = pending_password_setup_token(created["id"])

    weak = client.post(
        "/api/auth/password-setup/complete",
        json={"new_password": "short", "token": raw_token},
    )
    assert weak.status_code == 400

    # Password policy: length + upper + lower + digit + special character.
    for candidate in (
        "Short1!",            # too short
        "lowercase1!",        # missing uppercase
        "UPPERCASE1!",        # missing lowercase
        "NoDigitsHere!",      # missing digit
        "NoSpecial1234",      # missing special character
    ):
        rejected = client.post(
            "/api/auth/password-setup/complete",
            json={"new_password": candidate, "token": raw_token},
        )
        assert rejected.status_code == 400, candidate
        assert rejected.json()["detail"]["code"] == "PASSWORD_POLICY_VIOLATION", candidate

    # Token still valid after a rejected attempt.
    validate = client.post("/api/auth/password-setup/validate", params={"token": raw_token})
    assert validate.status_code == 200
    assert validate.json()["data"]["valid"] is True

    # The compliant password passes.
    complete_password_setup(client, created["id"], "StrongPass1!")


def test_patch_legacy_non_email_user_with_same_username_stays_compatible():
    headers = auth_headers()
    users = app.state.user_repository.users
    users["legacy-user"] = {
        "display_name": "Legacy User",
        "id": "user_legacy",
        "password_hash": "x",
        "roles": ["viewer"],
        "status": "active",
        "username": "legacy-user",
    }
    updated = client.patch(
        "/api/users/user_legacy",
        headers=headers,
        json={"display_name": "Legacy Updated", "username": "legacy-user"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["display_name"] == "Legacy Updated"
    assert updated.json()["data"]["username"] == "legacy-user"


def test_patch_rejects_changing_login_account():
    headers = auth_headers()
    created = client.post(
        "/api/users",
        headers=headers,
        json={
            "display_name": "不可改账号",
            "roles": ["viewer"],
            "username": f"immutable-{uuid4().hex[:8]}@example.com",
        },
    ).json()["data"]
    response = client.patch(
        f"/api/users/{created['id']}",
        headers=headers,
        json={"username": "other@example.com"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_invitation_link_when_frontend_base_url_missing_reports_configuration_error(monkeypatch):
    headers = auth_headers()
    configure_email_delivery(headers)
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "frontend_base_url", "")
    monkeypatch.setattr(settings, "dingtalk_frontend_base_url", "")
    monkeypatch.setattr(settings, "cors_origins", "")
    email = f"no-frontend-{uuid4().hex[:8]}@example.com"
    created = client.post(
        "/api/users",
        headers=headers,
        json={"display_name": "缺少前端地址", "roles": ["viewer"], "username": email},
    )
    assert created.status_code == 200, created.text
    payload = created.json()["data"]
    assert payload["invitation_email_sent"] is False
    assert payload["invitation_email_error"] == "FRONTEND_BASE_URL_NOT_CONFIGURED"


def test_password_policy_helper_reports_exact_missing_components():
    from app.core.security import password_policy_message, password_policy_violations

    assert password_policy_violations("StrongPass1!") == []
    assert password_policy_message("StrongPass1!") is None
    assert password_policy_violations("Ab1!") == ["至少 8 位"]
    assert "英文大写字母" in password_policy_violations("lowercase1!")
    assert "英文小写字母" in password_policy_violations("UPPERCASE1!")
    assert "数字" in password_policy_violations("NoDigitsHere!")
    assert "特殊字符" in password_policy_violations("NoSpecial1234")
    assert "英文大写字母" in password_policy_violations("short1!")
    # Whitespace does not count as a special character.
    assert "特殊字符" in password_policy_violations("No Special 123A")


def test_profile_password_change_also_enforces_password_policy():
    headers = auth_headers()
    response = client.patch(
        "/api/auth/profile",
        headers=headers,
        json={"current_password": "admin123", "new_password": "weakpassword"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "PASSWORD_POLICY_VIOLATION"


def test_existing_users_are_preserved_with_existing_login_methods():
    headers = auth_headers()
    listed = client.get("/api/users", headers=headers)
    assert listed.status_code == 200
    usernames = {item["username"] for item in listed.json()["data"]["items"]}
    assert "admin@example.com" in usernames
    assert "reviewer@example.com" in usernames
    admin_login = client.post(
        "/api/auth/login",
        json={"username": "admin@example.com", "password": "admin123"},
    )
    assert admin_login.status_code == 200
    assert json.dumps(client.get("/api/users", headers=headers).json()).find("password_hash") == -1
