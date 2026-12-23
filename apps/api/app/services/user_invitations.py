"""Email invitations that let newly created users set their own login password."""

from __future__ import annotations

from html import escape
from typing import Any
from urllib.parse import urlencode

from fastapi import HTTPException, Request

from app.core.config import get_settings
from app.services.system_settings import send_system_email

PASSWORD_SETUP_PURPOSE = "initial_password_setup"
PASSWORD_RESET_PURPOSE = "password_reset"
settings = get_settings()


def _email_copy(purpose: str) -> dict[str, str]:
    if purpose == PASSWORD_RESET_PURPOSE:
        return {
            "button": "重置登录密码",
            "intro": "管理员已为您重置 IT AI Brain 账号登录密码，请点击以下链接设置新的登录密码：",
            "subject": "【IT AI Brain】重置登录密码",
        }
    return {
        "button": "设置登录密码",
        "intro": "管理员已为您开通 IT AI Brain 账号，请点击以下链接设置登录密码：",
        "subject": "【IT AI Brain】设置登录密码",
    }


def frontend_base_url() -> str:
    configured = getattr(settings, "frontend_base_url", "") or getattr(
        settings,
        "dingtalk_frontend_base_url",
        "",
    )
    if configured:
        return configured.rstrip("/")
    origins = settings.cors_origin_list
    return origins[0].rstrip("/") if origins else ""


def password_setup_link(token: str) -> str:
    query = urlencode({"token": token})
    base_url = frontend_base_url()
    if not base_url:
        # Never email a relative path or the API host: the recipient could not open it.
        raise RuntimeError(
            "FRONTEND_BASE_URL is required to build an absolute password setup link"
        )
    return f"{base_url}/set-password?{query}"


def issue_password_setup_token(
    request: Request,
    *,
    purpose: str = PASSWORD_SETUP_PURPOSE,
    user_id: str,
) -> str:
    repository = getattr(request.app.state, "password_setup_token_repository", None)
    if repository is None:
        raise RuntimeError("password_setup_token_repository is not configured")
    return repository.create_token(
        created_by="system",
        expires_in_seconds=int(getattr(settings, "password_setup_token_ttl_seconds", 72 * 3600)),
        purpose=purpose,
        user_id=user_id,
    )


def build_password_setup_email(
    *,
    display_name: str,
    link: str,
    purpose: str = PASSWORD_SETUP_PURPOSE,
    ttl_hours: int,
) -> tuple[str, str]:
    copy = _email_copy(purpose)
    body = "\n".join(
        [
            f"{display_name}，您好：",
            "",
            copy["intro"],
            link,
            "",
            f"该链接 {ttl_hours} 小时内有效，且仅可使用一次。设置完成后即可使用邮箱和该密码登录。",
            "如果这不是您本人的账号或无相关申请，请忽略本邮件。",
        ]
    )
    return copy["subject"], body


def build_password_setup_html_email(
    *,
    display_name: str,
    link: str,
    purpose: str = PASSWORD_SETUP_PURPOSE,
    ttl_hours: int,
) -> str:
    """HTML alternative so mail clients render the setup link as clickable."""
    safe_name = escape(display_name)
    safe_link = escape(link, quote=True)
    copy = _email_copy(purpose)
    wrapper_style = (
        "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', "
        "'Microsoft YaHei', sans-serif; font-size: 14px; color: #1f2329; "
        "line-height: 1.7;"
    )
    button_style = (
        "display: inline-block; padding: 10px 24px; border-radius: 6px; "
        "background-color: #1677ff; color: #ffffff; text-decoration: none; "
        "font-weight: 600;"
    )
    link_style = "color: #1677ff; word-break: break-all;"
    expiry = (
        f"该链接 {ttl_hours} 小时内有效，且仅可使用一次。"
        "设置完成后即可使用邮箱和该密码登录。"
    )
    return "\n".join(
        [
            f'<div style="{wrapper_style}">',
            f"<p>{safe_name}，您好：</p>",
            f"<p>{escape(copy['intro'])}</p>",
            '<p style="margin: 20px 0;">',
            f'<a href="{safe_link}" style="{button_style}">{escape(copy["button"])}</a>',
            "</p>",
            "<p>如果按钮无法点击，请复制以下链接到浏览器打开：<br />",
            f'<a href="{safe_link}" style="{link_style}">{safe_link}</a></p>',
            f"<p>{expiry}</p>",
            '<p style="color: #8c8c8c;">如果这不是您本人的账号或无相关申请，请忽略本邮件。</p>',
            "</div>",
        ]
    )


def send_password_setup_invitation(
    request: Request,
    *,
    display_name: str,
    email: str,
    purpose: str = PASSWORD_SETUP_PURPOSE,
    token: str,
) -> dict[str, Any]:
    try:
        link = password_setup_link(token)
    except RuntimeError:
        return {
            "invitation_email_error": "FRONTEND_BASE_URL_NOT_CONFIGURED",
            "invitation_email_message": "Frontend base URL is not configured",
            "invitation_email_sent": False,
        }
    ttl_seconds = int(getattr(settings, "password_setup_token_ttl_seconds", 72 * 3600))
    ttl_hours = max(1, ttl_seconds // 3600)
    subject, body = build_password_setup_email(
        display_name=display_name,
        link=link,
        purpose=purpose,
        ttl_hours=ttl_hours,
    )
    html_body = build_password_setup_html_email(
        display_name=display_name,
        link=link,
        purpose=purpose,
        ttl_hours=ttl_hours,
    )
    try:
        result = send_system_email(
            request.app.state.store,
            body=body,
            html_body=html_body,
            recipients=[email],
            subject=subject,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "EMAIL_DELIVERY_FAILED"}
        return {
            "invitation_email_error": str(detail.get("code") or "EMAIL_DELIVERY_FAILED"),
            "invitation_email_message": str(
                detail.get("message") or "Invitation email delivery failed"
            ),
            "invitation_email_sent": False,
        }
    return {
        "invitation_email_error": None,
        "invitation_email_message": None,
        "invitation_email_sent": True,
        "invitation_message_id": result.get("message_id"),
    }
