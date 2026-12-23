"""One-time, single-use tokens for email-based password setup."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.db import DatabaseConnectionPool

DEFAULT_TOKEN_TTL_SECONDS = 72 * 3600


def _token_digest(*, token: str, secret_key: str) -> str:
    return hmac.new(
        secret_key.encode("utf-8"),
        f"password-setup:{token}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class MemoryPasswordSetupTokenRepository:
    def __init__(self, *, secret_key: str) -> None:
        self.secret_key = secret_key
        self.tokens: dict[str, dict[str, Any]] = {}

    def create_token(
        self,
        *,
        created_by: str,
        expires_in_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
        purpose: str = "initial_password_setup",
        user_id: str,
    ) -> str:
        self._cleanup_expired()
        # A fresh invitation invalidates earlier links for the same user.
        for token_id in [
            key
            for key, payload in self.tokens.items()
            if payload["user_id"] == user_id and payload["consumed_at"] is None
        ]:
            del self.tokens[token_id]
        raw_token = secrets.token_urlsafe(32)
        self.tokens[raw_token] = {
            "consumed_at": None,
            "created_by": created_by,
            "expires_at": _now() + timedelta(seconds=expires_in_seconds),
            "purpose": purpose,
            "user_id": user_id,
        }
        return raw_token

    def inspect_token(self, *, token: str | None, purpose: str) -> dict[str, Any] | None:
        if not token:
            return None
        payload = self.tokens.get(token)
        if payload is None or payload.get("purpose") != purpose:
            return None
        if payload.get("consumed_at") is not None or payload["expires_at"] <= _now():
            return None
        return dict(payload)

    def consume_token(self, *, token: str | None, purpose: str) -> dict[str, Any] | None:
        if not token:
            return None
        payload = self.tokens.pop(token, None)
        if payload is None or payload.get("purpose") != purpose:
            return None
        if payload["expires_at"] <= _now():
            return None
        return dict(payload)

    def _cleanup_expired(self) -> None:
        now = _now()
        for token in [
            key for key, payload in self.tokens.items() if payload["expires_at"] <= now
        ]:
            del self.tokens[token]


class PostgresPasswordSetupTokenRepository:
    def __init__(self, database_url: str, *, pool_max_size: int = 5, secret_key: str) -> None:
        self.database_url = database_url
        self.secret_key = secret_key
        self._pool = DatabaseConnectionPool(
            factory=self._open_connection,
            max_size=pool_max_size,
        )

    def _open_connection(self):
        from time import sleep

        import psycopg

        last_error: Exception | None = None
        for _ in range(20):
            try:
                return psycopg.connect(self.database_url)
            except psycopg.OperationalError as exc:
                last_error = exc
                sleep(0.5)
        raise last_error or RuntimeError("PostgreSQL connection failed")

    def _connect(self):
        return self._pool.connection(autocommit=True)

    def create_token(
        self,
        *,
        created_by: str,
        expires_in_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
        purpose: str = "initial_password_setup",
        user_id: str,
    ) -> str:
        raw_token = secrets.token_urlsafe(32)
        digest = _token_digest(token=raw_token, secret_key=self.secret_key)
        token_id = f"pwd_setup_{secrets.token_hex(12)}"
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM auth_password_setup_tokens WHERE expires_at <= now()"
                )
                cursor.execute(
                    """
                    UPDATE auth_password_setup_tokens
                    SET consumed_at = now(), updated_at = now()
                    WHERE user_id = %s AND consumed_at IS NULL
                    """,
                    (user_id,),
                )
                cursor.execute(
                    """
                    INSERT INTO auth_password_setup_tokens (
                      id, user_id, token_hash, purpose, created_by, expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s, now() + (%s * interval '1 second'))
                    """,
                    (token_id, user_id, digest, purpose, created_by, expires_in_seconds),
                )
        return raw_token

    def inspect_token(self, *, token: str | None, purpose: str) -> dict[str, Any] | None:
        if not token:
            return None
        digest = _token_digest(token=token, secret_key=self.secret_key)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT user_id, created_by, expires_at
                    FROM auth_password_setup_tokens
                    WHERE token_hash = %s
                      AND purpose = %s
                      AND consumed_at IS NULL
                      AND expires_at > now()
                    """,
                    (digest, purpose),
                )
                row = cursor.fetchone()
        if row is None:
            return None
        return {"user_id": row[0], "created_by": row[1], "expires_at": row[2].isoformat()}

    def consume_token(self, *, token: str | None, purpose: str) -> dict[str, Any] | None:
        if not token:
            return None
        digest = _token_digest(token=token, secret_key=self.secret_key)
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE auth_password_setup_tokens
                    SET consumed_at = now(), updated_at = now()
                    WHERE token_hash = %s
                      AND purpose = %s
                      AND consumed_at IS NULL
                      AND expires_at > now()
                    RETURNING user_id, created_by, expires_at
                    """,
                    (digest, purpose),
                )
                row = cursor.fetchone()
        if row is None:
            return None
        return {"user_id": row[0], "created_by": row[1], "expires_at": row[2].isoformat()}
