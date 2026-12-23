"""Personal workspace API: aggregate "my" todos and counters.

Login-only endpoints; data isolation is enforced by ownership filters inside
the aggregation service (no permission gate by design, see
docs/02-specs/enterprise-ai-brain/personal-workbench-design.md).
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, api_error, store
from app.core.trace import envelope, get_trace_id
from app.services.personal_workspace import (
    TODO_TYPES,
    collect_todos,
    personal_summary,
)

router = APIRouter(prefix="/api/personal-workspace", tags=["personal-workspace"])


def _started_at(request: Request) -> float | None:
    started_at = getattr(request.state, "started_at", None)
    return started_at if isinstance(started_at, float) else None


def _validate_todo_type(todo_type: str | None) -> None:
    if todo_type is not None and todo_type not in TODO_TYPES:
        raise api_error(
            422,
            "VALIDATION_ERROR",
            f"Unsupported todo_type, expected one of {', '.join(TODO_TYPES)}",
        )


@router.get("/summary")
def workspace_summary(
    request: Request,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    started_at = _started_at(request) or perf_counter()
    payload = personal_summary(store(request), user)
    payload["generated_at"] = None
    return envelope(payload, get_trace_id(request))


@router.get("/todos")
def workspace_todos(
    request: Request,
    todo_type: str | None = None,
    keyword: str | None = None,
    product_id: str | None = None,
    page: int | None = Query(default=None, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=100),
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    started_at = _started_at(request) or perf_counter()
    _validate_todo_type(todo_type)
    result = collect_todos(store(request), user, todo_type=todo_type)
    items = result["items"]
    if product_id:
        items = [item for item in items if item.get("product_id") == product_id]
    if keyword:
        needle = keyword.strip().lower()
        if needle:
            items = [
                item
                for item in items
                if needle in str(item.get("title") or "").lower()
                or needle in str(item.get("product_name") or "").lower()
            ]
    resolved_page = page or 1
    resolved_page_size = page_size or 20
    total = len(items)
    offset = (resolved_page - 1) * resolved_page_size
    page_items = items[offset : offset + resolved_page_size]
    payload = {
        "items": page_items,
        "total": total,
        "page": resolved_page,
        "page_size": resolved_page_size,
        "by_type": result["by_type"],
        "truncated": result["truncated"] if todo_type is None else False,
    }
    return envelope(payload, get_trace_id(request))
