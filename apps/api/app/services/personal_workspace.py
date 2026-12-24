"""Personal workspace aggregation service.

Read-only projection of "my" todos across business source tables. No new
fact tables; ownership filters are pushed into the source queries.

Dual-mode data access, same pattern as audit/dashboard services:
- PostgreSQL runtime: ``current_store.repository`` provides typed queries.
- Memory/test mode: read ``MemoryStore`` collections directly.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from typing import Any

TODO_TYPES = (
    "human_review",
    "decision_request",
    "assistant_draft",
    "knowledge_deposit",
    "requirement",
    "bug",
    "ai_task",
    "rd_work_item",
)

TODO_TYPE_LABELS = {
    "human_review": "人工评审",
    "decision_request": "协同决策",
    "assistant_draft": "助理草案",
    "knowledge_deposit": "知识沉淀",
    "requirement": "我的需求",
    "bug": "我的 Bug",
    "ai_task": "异常 AI 任务",
    "rd_work_item": "研发工作项",
}

TODO_TYPE_ICONS = {
    "human_review": "AuditOutlined",
    "decision_request": "ApartmentOutlined",
    "assistant_draft": "RobotOutlined",
    "knowledge_deposit": "BookOutlined",
    "requirement": "FileDoneOutlined",
    "bug": "BugOutlined",
    "ai_task": "ClusterOutlined",
    "rd_work_item": "ProjectOutlined",
}

# AI 任务被视为"待处理"的异常状态（cancelled 是用户主动取消，不属于待办）。
AI_TASK_ALERT_STATUSES = {"failed", "blocked"}

# 需求处于这些状态时视为"待我处理"。
REQUIREMENT_OPEN_STATUSES = {
    "submitted",
    "pending_approval",
    "approved",
    "designing",
    "rejected",
}

BUG_OPEN_EXCLUDED_STATUS = {"closed"}

_PENDING_REVIEW_PAGE_SIZE = 100
_SOURCE_PAGE_LIMIT = 200


def _memory_rows(current_store: Any, collection: str) -> list[dict[str, Any]]:
    rows = getattr(current_store, collection, None)
    if isinstance(rows, dict):
        return list(rows.values())
    if isinstance(rows, list):
        return list(rows)
    return []


def _repository(current_store: Any) -> Any | None:
    repository = getattr(current_store, "repository", None)
    return repository if repository is not None else None


def _rows_or_memory(
    current_store: Any,
    collection: str,
    repository_method: str,
    repository_query: Callable[[Any], list[dict[str, Any]]],
    memory_filter: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Repository mode wins when the typed query exists; otherwise memory rows.

    Mirrors the dual-mode access pattern used by audit/dashboard services.
    """
    repository = _repository(current_store)
    if repository is not None:
        method = getattr(repository, repository_method, None)
        if callable(method):
            return repository_query(method)
    return memory_filter(_memory_rows(current_store, collection))


def _iso(value: Any) -> Any:
    return value


def _sort_desc(rows: list[dict[str, Any]], key: str = "created_at") -> list[dict[str, Any]]:
    return sorted(
        rows,
        key=lambda row: (str(row.get(key) or ""), str(row.get("id") or "")),
        reverse=True,
    )


def _identity_keys(user: dict[str, Any]) -> list[str]:
    keys = {
        str(user.get("id") or ""),
        str(user.get("username") or ""),
        str(user.get("email") or ""),
        str(user.get("display_name") or ""),
    }
    return [key for key in keys if key]


def _deep_link_with_filters(path: str, user: dict[str, Any], title: str) -> str:
    """Deep-link to a delivery list page pre-filtered for the current user."""
    assignee = str(user.get("username") or user.get("email") or "")
    params: dict[str, str] = {}
    if assignee:
        params["assignee"] = assignee
    if title:
        params["title"] = title
    if not params:
        return path
    query = urllib.parse.urlencode(params)
    return f"{path}?{query}"


def _requirement_deeplink(row: dict[str, Any], user: dict[str, Any]) -> str:
    return _deep_link_with_filters(
        "/delivery/requirements", user, str(row.get("title") or "")
    )


def _bug_deeplink(row: dict[str, Any], user: dict[str, Any]) -> str:
    return _deep_link_with_filters("/delivery/bugs", user, str(row.get("title") or ""))


def _product_name(rows: dict[str, dict[str, Any]], product_id: Any) -> str:
    product = rows.get(str(product_id or ""))
    return str(product.get("name") or "") if isinstance(product, dict) else ""


def _make_todo(
    *,
    todo_type: str,
    source_id: str,
    title: str,
    status: str,
    created_at: Any,
    deeplink: str,
    product_id: str = "",
    product_name: str = "",
    priority: str = "P1",
    deadline: Any = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"{todo_type}:{source_id}",
        "todo_type": todo_type,
        "type_label": TODO_TYPE_LABELS.get(todo_type, todo_type),
        "title": title,
        "status": status,
        "priority": priority,
        "product_id": product_id,
        "product_name": product_name,
        "created_at": _iso(created_at),
        "deadline": deadline,
        "deeplink": deeplink,
        "payload": payload or {},
    }


# ---------------------------------------------------------------------------
# Source collectors. Each returns a list of TodoItem dicts for the user.
# ---------------------------------------------------------------------------


def _collect_human_reviews(current_store: Any, user: dict[str, Any]) -> list[dict[str, Any]]:
    """Reuse the production pending-review read path (task_read_details) so
    visibility rules (task_read_scope + product scope) stay in one place."""
    from app.services.task_read_details import pending_reviews_response

    payload = pending_reviews_response(
        current_store=current_store,
        page=1,
        page_size=_PENDING_REVIEW_PAGE_SIZE,
        user=user,
    )
    items = payload.get("items") or []
    todos: list[dict[str, Any]] = []
    for item in items:
        if str(item.get("status") or "pending") != "pending":
            continue
        ai_task_id = str(item.get("ai_task_id") or "")
        todos.append(
            _make_todo(
                todo_type="human_review",
                source_id=str(item.get("id") or ""),
                title=str(item.get("title") or f"待评审：{ai_task_id}"),
                status="pending",
                created_at=item.get("created_at"),
                deeplink=f"/delivery/rd-tasks?task_id={ai_task_id}",
                product_id=str(item.get("product_id") or ""),
                product_name=str(item.get("product_name") or ""),
                payload={"ai_task_id": ai_task_id, "stage": item.get("stage")},
            )
        )
    return todos


def _decision_matches_user(
    current_store: Any, selector: Any, user: dict[str, Any]
) -> bool:
    from app.services.rd_collaboration_decisions import _matches_selector

    return _matches_selector(current_store, user, selector)


def _collect_decision_requests(
    current_store: Any, user: dict[str, Any]
) -> list[dict[str, Any]]:
    repository = _repository(current_store)
    rows: list[dict[str, Any]] = []
    if repository is not None:
        list_all = getattr(repository, "list_decision_requests_all", None)
        if callable(list_all):
            rows = list(list_all(status="pending"))
    if not rows:
        rows = [
            row
            for row in _memory_rows(current_store, "decision_requests")
            if str(row.get("status") or "") == "pending"
        ]

    todos: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("status") or "") != "pending":
            continue
        expires_at = row.get("expires_at")
        if not _decision_matches_user(current_store, row.get("decision_actor_selector"), user):
            continue
        subject_id = str(row.get("subject_id") or "")
        todos.append(
            _make_todo(
                todo_type="decision_request",
                source_id=str(row.get("id") or ""),
                title=str(row.get("decision_type") or "协同决策")
                + f"：{row.get('subject_type') or ''} {subject_id}",
                status="pending",
                created_at=row.get("created_at"),
                deeplink=f"/delivery/rd-collaboration",
                deadline=expires_at,
                payload={
                    "decision_request_id": str(row.get("id") or ""),
                    "subject_type": row.get("subject_type"),
                    "subject_id": subject_id,
                },
            )
        )
    return todos


def _collect_assistant_drafts(
    current_store: Any, user: dict[str, Any]
) -> list[dict[str, Any]]:
    user_id = str(user.get("id") or "")
    rows = _rows_or_memory(
        current_store,
        "assistant_action_drafts",
        "list_assistant_action_drafts",
        lambda list_drafts: list(list_drafts(user_id=user_id)),
        lambda memory_rows: [
            row for row in memory_rows if str(row.get("user_id") or "") == user_id
        ],
    )
    todos: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("status") or "") != "pending":
            continue
        draft_id = str(row.get("id") or "")
        todos.append(
            _make_todo(
                todo_type="assistant_draft",
                source_id=draft_id,
                title=str(row.get("title") or "助理动作草案待确认"),
                status="pending",
                created_at=row.get("created_at"),
                deeplink=f"/assistant?draft_id={draft_id}",
                payload={"draft_id": draft_id, "action": row.get("action")},
            )
        )
    return todos


def _collect_knowledge_deposits(
    current_store: Any, user: dict[str, Any]
) -> list[dict[str, Any]]:
    permissions = set(user.get("permissions") or [])
    roles = set(user.get("roles") or [])
    if not ("knowledge.deposit.decide" in permissions or "admin" in roles):
        return []
    rows = _rows_or_memory(
        current_store,
        "knowledge_deposits",
        "list_knowledge_deposits",
        lambda list_deposits: list(list_deposits(status="pending")),
        lambda memory_rows: [
            row for row in memory_rows if str(row.get("status") or "") == "pending"
        ],
    )
    todos: list[dict[str, Any]] = []
    for row in rows:
        todos.append(
            _make_todo(
                todo_type="knowledge_deposit",
                source_id=str(row.get("id") or ""),
                title=str(row.get("title") or "知识沉淀待确认"),
                status="pending",
                created_at=row.get("created_at"),
                deeplink="/assets/knowledge",
                payload={"deposit_id": str(row.get("id") or "")},
            )
        )
    return todos


def _collect_requirements(
    current_store: Any, user: dict[str, Any], product_names: dict[str, str]
) -> list[dict[str, Any]]:
    identity_keys = _identity_keys(user)
    rows = _rows_or_memory(
        current_store,
        "requirements",
        "list_requirement_summaries_by_assignees",
        lambda list_by_assignee: list(list_by_assignee(assignees=identity_keys)),
        lambda memory_rows: [
            row
            for row in memory_rows
            if str(row.get("assignee") or "") in identity_keys
            and str(row.get("status") or "") in REQUIREMENT_OPEN_STATUSES
        ],
    )
    todos: list[dict[str, Any]] = []
    for row in rows:
        status = str(row.get("status") or "")
        if status not in REQUIREMENT_OPEN_STATUSES:
            continue
        product_id = str(row.get("product_id") or "")
        todos.append(
            _make_todo(
                todo_type="requirement",
                source_id=str(row.get("id") or ""),
                title=str(row.get("title") or "需求待处理"),
                status=status,
                created_at=row.get("created_at"),
                deeplink=_requirement_deeplink(row, user),
                product_id=product_id,
                product_name=product_names.get(product_id, ""),
                priority=str(row.get("priority") or "P1"),
                payload={"requirement_id": str(row.get("id") or "")},
            )
        )
    return todos


def _collect_bugs(
    current_store: Any, user: dict[str, Any], product_names: dict[str, str]
) -> list[dict[str, Any]]:
    identity_keys = _identity_keys(user)
    rows = _rows_or_memory(
        current_store,
        "bugs",
        "list_bug_summaries_by_assignees",
        lambda list_by_assignee: list(list_by_assignee(assignees=identity_keys)),
        lambda memory_rows: [
            row
            for row in memory_rows
            if str(row.get("assignee") or "") in identity_keys
            and str(row.get("status") or "") not in BUG_OPEN_EXCLUDED_STATUS
        ],
    )
    todos: list[dict[str, Any]] = []
    for row in rows:
        status = str(row.get("status") or "")
        if status in BUG_OPEN_EXCLUDED_STATUS:
            continue
        product_id = str(row.get("product_id") or "")
        todos.append(
            _make_todo(
                todo_type="bug",
                source_id=str(row.get("id") or ""),
                title=str(row.get("title") or "Bug 待处理"),
                status=status,
                created_at=row.get("created_at"),
                deeplink=_bug_deeplink(row, user),
                product_id=product_id,
                product_name=product_names.get(product_id, ""),
                priority=str(row.get("severity") or "P1"),
                payload={"bug_id": str(row.get("id") or "")},
            )
        )
    return todos


def _collect_ai_tasks(
    current_store: Any, user: dict[str, Any], product_names: dict[str, str]
) -> list[dict[str, Any]]:
    user_id = str(user.get("id") or "")
    rows = _rows_or_memory(
        current_store,
        "ai_tasks",
        "list_ai_task_summaries",
        lambda list_summaries: list(
            list_summaries(created_by=user_id, limit=_SOURCE_PAGE_LIMIT)
        ),
        lambda memory_rows: [
            row for row in memory_rows if str(row.get("created_by") or "") == user_id
        ],
    )
    todos: list[dict[str, Any]] = []
    for row in rows:
        status = str(row.get("status") or "")
        if status not in AI_TASK_ALERT_STATUSES:
            continue
        product_id = str(row.get("product_id") or "")
        todos.append(
            _make_todo(
                todo_type="ai_task",
                source_id=str(row.get("id") or ""),
                title=str(row.get("title") or "AI 任务异常"),
                status=status,
                created_at=row.get("created_at"),
                deeplink=f"/delivery/rd-tasks?task_id={row.get('id')}",
                product_id=product_id,
                product_name=product_names.get(product_id, ""),
                payload={"ai_task_id": str(row.get("id") or "")},
            )
        )
    return todos


def _collect_rd_work_items(
    current_store: Any, user: dict[str, Any]
) -> list[dict[str, Any]]:
    user_id = str(user.get("id") or "")
    repository = _repository(current_store)
    rows: list[dict[str, Any]] = []
    if repository is not None:
        list_by_seat = getattr(repository, "list_rd_work_items_waiting_for_user", None)
        if callable(list_by_seat):
            rows = list(list_by_seat(user_id=user_id))
    if repository is None:
        seats = [
            seat
            for seat in _memory_rows(current_store, "rd_run_seats")
            if str(seat.get("human_user_id") or "") == user_id
            and str(seat.get("status") or "") == "active"
        ]
        seat_run_ids = {str(seat.get("collaboration_run_id") or "") for seat in seats}
        reviewer_seat_ids = {str(seat.get("id") or "") for seat in seats}
        rows = [
            row
            for row in _memory_rows(current_store, "rd_work_items")
            if str(row.get("status") or "") in {"waiting_human", "blocked"}
            and (
                str(row.get("collaboration_run_id") or "") in seat_run_ids
                or str(row.get("reviewer_seat_id") or "") in reviewer_seat_ids
            )
        ]
    todos: list[dict[str, Any]] = []
    for row in rows:
        status = str(row.get("status") or "")
        run_id = str(row.get("collaboration_run_id") or "")
        todos.append(
            _make_todo(
                todo_type="rd_work_item",
                source_id=str(row.get("id") or ""),
                title=str(row.get("title") or "研发工作项待人工处理"),
                status=status,
                created_at=row.get("created_at"),
                deeplink="/delivery/rd-collaboration",
                payload={
                    "work_item_id": str(row.get("id") or ""),
                    "collaboration_run_id": run_id,
                },
            )
        )
    return todos


_COLLECTORS: tuple[tuple[str, Callable[..., list[dict[str, Any]]]], ...] = (
    ("human_review", _collect_human_reviews),
    ("decision_request", _collect_decision_requests),
    ("assistant_draft", _collect_assistant_drafts),
    ("knowledge_deposit", _collect_knowledge_deposits),
    ("requirement", _collect_requirements),
    ("bug", _collect_bugs),
    ("ai_task", _collect_ai_tasks),
    ("rd_work_item", _collect_rd_work_items),
)


def _product_name_map(current_store: Any) -> dict[str, str]:
    repository = _repository(current_store)
    names: dict[str, str] = {}
    if repository is not None:
        load_config = getattr(repository, "load_product_config", None)
        if callable(load_config):
            payload = load_config() or {}
            for product in (payload.get("products") or {}).values():
                names[str(product.get("id") or "")] = str(product.get("name") or "")
            return names
    for product in _memory_rows(current_store, "products"):
        names[str(product.get("id") or "")] = str(product.get("name") or "")
    return names


def collect_todos(
    current_store: Any,
    user: dict[str, Any],
    *,
    todo_type: str | None = None,
) -> dict[str, Any]:
    """Aggregate todos of one type (or all) for the current user.

    Returns ``{"items": [...], "truncated": bool, "by_type": {...}}``.
    """
    product_names = _product_name_map(current_store)
    selected = [todo_type] if todo_type else [name for name, _ in _COLLECTORS]
    items: list[dict[str, Any]] = []
    truncated = False
    for name, collector in _COLLECTORS:
        if name not in selected:
            continue
        if name in {"requirement", "bug", "ai_task"}:
            collected = collector(current_store, user, product_names)
        else:
            collected = collector(current_store, user)
        if todo_type is None:
            if len(collected) > _PENDING_REVIEW_PAGE_SIZE:
                collected = collected[:_PENDING_REVIEW_PAGE_SIZE]
                truncated = True
        items.extend(collected)
    items = _sort_desc(items)
    by_type: dict[str, int] = {}
    for item in items:
        by_type[item["todo_type"]] = by_type.get(item["todo_type"], 0) + 1
    return {"items": items, "truncated": truncated, "by_type": by_type}


def personal_summary(current_store: Any, user: dict[str, Any]) -> dict[str, Any]:
    result = collect_todos(current_store, user)
    items = result["items"]
    todos_by_type: dict[str, int] = {}
    for item in items:
        todos_by_type[item["todo_type"]] = todos_by_type.get(item["todo_type"], 0) + 1
    mine_requirements = todos_by_type.get("requirement", 0)
    mine_bugs = todos_by_type.get("bug", 0)
    return {
        "todos": {"total": len(items), "by_type": todos_by_type},
        "mine": {
            "requirements": mine_requirements,
            "bugs": mine_bugs,
        },
        "generated_at": None,
        "truncated": result["truncated"],
    }
