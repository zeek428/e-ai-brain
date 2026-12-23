"""Role occupancy queries and role deletion, split out of the authorization repository.

These helpers cover the role-management reads/writes added for "who is using this
role" and "delete an unassigned custom role". They are mixed into both the
in-memory compatibility repository and the PostgreSQL repository so the main
authorization module stays within its architecture line budget.
"""

from __future__ import annotations

import json
from uuid import uuid4


class RoleMembershipMixin:
    # ------------------------------------------------------------------
    # Memory-backed implementations (CompatibilityAuthorizationRepository)
    # ------------------------------------------------------------------
    def delete_role(
        self,
        role_id_or_code: str,
        *,
        actor_id: str,
        trace_id: str,
    ) -> bool | None:
        role = self._find_role(role_id_or_code)
        if role is None:
            return None
        if role.get("is_system"):
            raise ValueError("SYSTEM_ROLE_PROTECTED")
        assigned_users = [
            user_id
            for user_id, role_codes in self._user_role_grants.items()
            if role["code"] in role_codes
        ]
        if assigned_users:
            raise ValueError("ROLE_IN_USE")
        before = self._role_detail(role)
        self._roles.pop(role["code"], None)
        self._role_menu_grants.pop(role["code"], None)
        self._role_scope_grants.pop(role["code"], None)
        self._record_role_mutation(
            role_id=role["id"],
            event_type="role.deleted",
            audit_event_type="system.role.deleted",
            before_payload=before,
            after_payload={},
            actor_id=actor_id,
            trace_id=trace_id,
        )
        return True

    def role_user_counts(self) -> dict[str, int]:
        """Return {role_code: active user count} for role occupancy display."""
        return {
            role_code: len(user_ids)
            for role_code, user_ids in self.role_user_ids_map().items()
        }

    def role_user_ids_map(self) -> dict[str, list[str]]:
        """Return {role_code: [user_id, ...]} for active user-role grants."""
        assignments: dict[str, list[str]] = {}
        for user_id, role_codes in self._user_role_grants.items():
            for role_code in set(role_codes):
                assignments.setdefault(role_code, []).append(user_id)
        return {
            role_code: sorted(dict.fromkeys(user_ids))
            for role_code, user_ids in assignments.items()
        }

    def role_user_ids(self, role_code: str) -> list[str]:
        code = str(role_code or "").strip()
        if not code:
            return []
        return list(self.role_user_ids_map().get(code) or [])


class PostgresRoleMembershipMixin:
    # ------------------------------------------------------------------
    # PostgreSQL-backed overrides (PostgresAuthorizationRepository)
    # ------------------------------------------------------------------
    def delete_role(
        self,
        role_id_or_code: str,
        *,
        actor_id: str,
        trace_id: str,
    ) -> bool | None:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                row = self._postgres_role_row(cursor, role_id_or_code)
                if row is None:
                    return None
                before = self._postgres_role_detail_from_row(row, cursor=cursor)
                if before["is_system"]:
                    raise ValueError("SYSTEM_ROLE_PROTECTED")
                cursor.execute(
                    """
                    SELECT count(*) FROM user_roles
                    WHERE role_id = %s AND status = 'active'
                    """,
                    (before["id"],),
                )
                assigned = cursor.fetchone()
                if assigned and int(assigned[0] or 0) > 0:
                    raise ValueError("ROLE_IN_USE")
                cursor.execute("DELETE FROM roles WHERE id = %s", (before["id"],))
                self._insert_role_mutation(
                    cursor,
                    role_id=None,
                    event_type="role.deleted",
                    audit_event_type="system.role.deleted",
                    before_payload=before,
                    after_payload={},
                    actor_id=actor_id,
                    trace_id=trace_id,
                )
                cursor.execute(
                    """
                    INSERT INTO audit_events (
                      id, event_type, actor_id, ai_task_id, subject_type,
                      subject_id, payload, sequence
                    )
                    VALUES (%s, 'system.role.deleted', %s, NULL, 'role', %s, %s::jsonb, 0)
                    """,
                    (
                        f"audit_event_{uuid4().hex}",
                        actor_id,
                        before["id"],
                        json.dumps({"before": before, "after": {}}, ensure_ascii=False),
                    ),
                )
                return True

    def role_user_counts(self) -> dict[str, int]:
        return {
            role_code: len(user_ids)
            for role_code, user_ids in self.role_user_ids_map().items()
        }

    def role_user_ids_map(self) -> dict[str, list[str]]:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT r.code, ur.user_id
                    FROM user_roles ur
                    JOIN roles r ON r.id = ur.role_id
                    WHERE ur.status = 'active'
                      AND ur.effective_from <= now()
                      AND (ur.expires_at IS NULL OR ur.expires_at > now())
                    ORDER BY r.code, ur.user_id
                    """
                )
                rows = cursor.fetchall()
        assignments: dict[str, list[str]] = {}
        for code, user_id in rows:
            assignments.setdefault(str(code), []).append(str(user_id))
        return {
            role_code: sorted(dict.fromkeys(user_ids))
            for role_code, user_ids in assignments.items()
        }

    def role_user_ids(self, role_code: str) -> list[str]:
        code = str(role_code or "").strip()
        if not code:
            return []
        return list(self.role_user_ids_map().get(code) or [])
