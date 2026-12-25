from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app.api.deps import CurrentUser, api_error, require_permissions, require_any_permission_or_roles, store
from app.core.listing import list_payload
from app.core.trace import envelope, get_trace_id
from app.services.product_config_context import (
    delete_product_config_record,
    ensure_enum,
    ensure_non_blank,
    ensure_unique_value,
    get_product_git_repository_record,
    get_product_record,
    get_product_version_branch_config_record,
    get_product_version_record,
    get_requirement_record,
    list_product_version_branch_config_records,
    list_product_version_records,
    payload_updates,
    product_config_query_repository,
    product_config_record_write_store,
    product_config_write_store,
    product_version_has_related_records,
    product_version_summary_projection,
    record_audit_event,
    save_product_config_record,
    save_requirement_record,
)
from app.services.product_scope import product_scope_filter, user_can_read_product
from app.services.product_version_dashboard import product_version_dashboard_response
from app.services.product_version_listing import list_all_product_versions_response
from app.services.version_status import (
    VERSION_STATUSES,
    build_version_advance_impact,
    validate_version_status_transition,
)

router = APIRouter(tags=["product_versions"])
PRODUCT_READ_PERMISSION = "product.read"
PRODUCT_MANAGE_PERMISSION = "product.manage"
# 迭代版本维护：产品负责人（产品成员职责里展示为「产品经理」）与研发负责人可以创建/维护，
# 测试负责人只能读版本与归集需求，不做版本生命周期维护。
VERSION_MANAGE_ROLES = {"product_owner", "rd_owner"}

BRANCH_CONFIG_STATUSES = {
    "not_created",
    "active",
    "testing",
    "merged",
    "released",
    "archived",
}
BRANCH_CONFIG_CREATION_SOURCES = {"manual", "ai_task", "github_sync", "gitlab_sync"}


class ProductVersionRequest(BaseModel):
    code: str | None = None
    name: str
    description: str | None = None
    status: str = "planning"
    start_date: str | None = None
    release_date: str | None = None


class ProductVersionPatchRequest(BaseModel):
    code: str | None = None
    name: str | None = None
    description: str | None = None
    status: str | None = None
    start_date: str | None = None
    release_date: str | None = None


class ProductVersionAdvanceStatusRequest(BaseModel):
    target_status: str
    reason: str | None = None
    force: bool = False
    preview_only: bool = False


class ProductVersionBranchConfigRequest(BaseModel):
    repository_id: str
    base_branch: str | None = None
    working_branch: str
    branch_status: str = "not_created"
    creation_source: str = "manual"
    description: str | None = None


class ProductVersionBranchConfigPatchRequest(BaseModel):
    base_branch: str | None = None
    working_branch: str | None = None
    branch_status: str | None = None
    creation_source: str | None = None
    description: str | None = None


def _ensure_product_scope(user: dict[str, Any], product_id: Any) -> None:
    if not user_can_read_product(user, product_id):
        raise api_error(404, "NOT_FOUND", "Product not found")


def _ensure_version_scope(user: dict[str, Any], version: dict[str, Any]) -> None:
    _ensure_product_scope(user, version.get("product_id"))


def _ensure_branch_config_scope(user: dict[str, Any], branch_config: dict[str, Any]) -> None:
    _ensure_product_scope(user, branch_config.get("product_id"))


def _public_branch_config(
    branch_config: dict[str, Any],
    current_store: Any,
) -> dict[str, Any]:
    repository: dict[str, Any] = {}
    missing_repository_projection = not (
        branch_config.get("repository_default_branch")
        and branch_config.get("repository_name")
        and branch_config.get("repository_path")
        and branch_config.get("repository_provider")
    )
    if missing_repository_projection:
        repository = (
            get_product_git_repository_record(
                current_store,
                str(branch_config["repository_id"]),
            )
            or {}
        )
    return {
        **branch_config,
        "repository_default_branch": branch_config.get("repository_default_branch")
        or repository.get("default_branch"),
        "repository_name": branch_config.get("repository_name") or repository.get("name"),
        "repository_path": branch_config.get("repository_path") or repository.get("project_path"),
        "repository_provider": branch_config.get("repository_provider")
        or repository.get("git_provider"),
    }


def _list_branch_configs(
    current_store: Any,
    version_id: str,
) -> list[dict[str, Any]]:
    repository = product_config_query_repository(current_store)
    if repository is not None:
        list_branch_configs = getattr(repository, "list_product_version_branch_configs", None)
        if callable(list_branch_configs):
            return list_branch_configs(version_id)
    items = [
        _public_branch_config(item, current_store)
        for item in list_product_version_branch_config_records(current_store, version_id)
    ]
    items.sort(key=lambda item: (item.get("repository_name") or "", item["working_branch"]))
    return items


def _ensure_branch_config_repository(
    current_store: Any,
    user: dict[str, Any],
    version: dict[str, Any],
    repository_id: str,
) -> dict[str, Any]:
    repository = get_product_git_repository_record(current_store, repository_id)
    if repository is None:
        raise api_error(404, "NOT_FOUND", "Product Git repository not found")
    if not user_can_read_product(user, repository.get("product_id")):
        raise api_error(404, "NOT_FOUND", "Product Git repository not found")
    if repository["product_id"] != version["product_id"]:
        raise api_error(
            400,
            "VERSION_BRANCH_REPOSITORY_PRODUCT_MISMATCH",
            "Repository must belong to the same product as the version",
        )
    return repository


@router.get("/api/product-versions")
def list_all_product_versions(
    request: Request,
    active_only: bool = False,
    code: str | None = None,
    name: str | None = None,
    product: str | None = None,
    product_id: str | None = None,
    status: str | None = None,
    page: int | None = Query(default=None, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=100),
    sort_by: str | None = None,
    sort_order: str = "asc",
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_permissions(user, {PRODUCT_READ_PERMISSION})
    if product_id is not None:
        _ensure_product_scope(user, product_id)
    return list_all_product_versions_response(
        active_only=active_only,
        code=code,
        current_store=store(request),
        name=name,
        page=page,
        page_size=page_size,
        product=product,
        product_id=product_id,
        product_scope_ids=product_scope_filter(user),
        request=request,
        sort_by=sort_by,
        sort_order=sort_order,
        status=status,
    )


@router.get("/api/products/{product_id}/versions")
def list_product_versions(
    product_id: str,
    request: Request,
    active_only: bool = False,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_permissions(user, {PRODUCT_READ_PERMISSION})
    _ensure_product_scope(user, product_id)
    current_store = store(request)
    if get_product_record(current_store, product_id) is None:
        raise api_error(404, "NOT_FOUND", "Product not found")
    items = list_product_version_records(current_store, product_id, active_only=active_only)
    items.sort(key=lambda item: item["code"])
    return list_payload(items, trace_id=get_trace_id(request))


@router.get("/api/product-versions/{version_id}/branch-configs")
def list_product_version_branch_configs(
    version_id: str,
    request: Request,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_permissions(user, {PRODUCT_READ_PERMISSION})
    current_store = product_config_record_write_store(store(request))
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    items = _list_branch_configs(current_store, version_id)
    return envelope({"items": items, "total": len(items)}, get_trace_id(request))


@router.get("/api/product-versions/{version_id}/dashboard")
def get_product_version_dashboard(
    version_id: str,
    request: Request,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_permissions(user, {PRODUCT_READ_PERMISSION})
    current_store = store(request)
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    dashboard = product_version_dashboard_response(
        current_store=current_store,
        user=user,
        version_id=version_id,
    )
    if dashboard is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_product_scope(user, dashboard["version"].get("product_id"))
    return envelope(dashboard, get_trace_id(request))


@router.post("/api/product-versions/{version_id}/branch-configs")
def create_product_version_branch_config(
    version_id: str,
    request: Request,
    payload: ProductVersionBranchConfigRequest,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_record_write_store(store(request))
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    repository = _ensure_branch_config_repository(
        current_store,
        user,
        version,
        payload.repository_id,
    )
    working_branch = ensure_non_blank(payload.working_branch, "working_branch")
    base_branch = ensure_non_blank(
        payload.base_branch or repository.get("default_branch") or "main",
        "base_branch",
    )
    ensure_enum(payload.branch_status, BRANCH_CONFIG_STATUSES, "branch status")
    ensure_enum(payload.creation_source, BRANCH_CONFIG_CREATION_SOURCES, "creation source")
    for item in _list_branch_configs(current_store, version_id):
        if item["version_id"] == version_id and item["repository_id"] == payload.repository_id:
            raise api_error(
                409,
                "VERSION_BRANCH_REPOSITORY_EXISTS",
                "Branch config for this repository already exists in the version",
            )
    branch_config_id = current_store.new_id("version_branch")
    branch_config = {
        "base_branch": base_branch,
        "branch_status": payload.branch_status,
        "creation_source": payload.creation_source,
        "description": payload.description,
        "id": branch_config_id,
        "product_id": version["product_id"],
        "repository_id": payload.repository_id,
        "version_id": version_id,
        "working_branch": working_branch,
    }
    audit_event = record_audit_event(
        current_store,
        event_type="product_version_branch_config.created",
        actor_id=user["id"],
        subject_type="product_version_branch_config",
        subject_id=branch_config_id,
        payload={
            "product_id": version["product_id"],
            "repository_id": payload.repository_id,
            "version_id": version_id,
        },
    )
    save_product_config_record(
        current_store,
        "product_version_branch_configs",
        branch_config,
        audit_event=audit_event,
    )
    return envelope(_public_branch_config(branch_config, current_store), get_trace_id(request))


@router.patch("/api/product-version-branch-configs/{branch_config_id}")
def patch_product_version_branch_config(
    branch_config_id: str,
    request: Request,
    payload: ProductVersionBranchConfigPatchRequest,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_record_write_store(store(request))
    branch_config = get_product_version_branch_config_record(current_store, branch_config_id)
    if branch_config is None:
        raise api_error(404, "NOT_FOUND", "Product version branch config not found")
    _ensure_branch_config_scope(user, branch_config)
    updates = payload_updates(payload)
    if "working_branch" in updates:
        updates["working_branch"] = ensure_non_blank(updates["working_branch"], "working_branch")
    if "base_branch" in updates:
        updates["base_branch"] = ensure_non_blank(updates["base_branch"], "base_branch")
    if "branch_status" in updates:
        ensure_enum(updates["branch_status"], BRANCH_CONFIG_STATUSES, "branch status")
    if "creation_source" in updates:
        ensure_enum(updates["creation_source"], BRANCH_CONFIG_CREATION_SOURCES, "creation source")
    branch_config = {**branch_config, **updates}
    audit_event = record_audit_event(
        current_store,
        event_type="product_version_branch_config.updated",
        actor_id=user["id"],
        subject_type="product_version_branch_config",
        subject_id=branch_config_id,
    )
    save_product_config_record(
        current_store,
        "product_version_branch_configs",
        branch_config,
        audit_event=audit_event,
    )
    return envelope(_public_branch_config(branch_config, current_store), get_trace_id(request))


@router.delete("/api/product-version-branch-configs/{branch_config_id}")
def delete_product_version_branch_config(
    branch_config_id: str,
    request: Request,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_record_write_store(store(request))
    branch_config = get_product_version_branch_config_record(current_store, branch_config_id)
    if branch_config is None:
        raise api_error(404, "NOT_FOUND", "Product version branch config not found")
    _ensure_branch_config_scope(user, branch_config)
    audit_event = record_audit_event(
        current_store,
        event_type="product_version_branch_config.deleted",
        actor_id=user["id"],
        subject_type="product_version_branch_config",
        subject_id=branch_config_id,
    )
    delete_product_config_record(
        current_store,
        "product_version_branch_configs",
        branch_config_id,
        audit_event=audit_event,
    )
    return envelope({"deleted": True, "id": branch_config_id}, get_trace_id(request))


@router.post("/api/products/{product_id}/versions")
def create_product_version(
    product_id: str,
    request: Request,
    payload: ProductVersionRequest,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    _ensure_product_scope(user, product_id)
    current_store = product_config_record_write_store(store(request))
    if get_product_record(current_store, product_id) is None:
        raise api_error(404, "NOT_FOUND", "Product not found")
    name = ensure_non_blank(payload.name, "name")
    ensure_enum(payload.status, VERSION_STATUSES, "product version status")
    version_id = current_store.new_id("version")
    code = ensure_non_blank(payload.code or version_id, "code")
    versions_for_product = {
        str(item["id"]): dict(item)
        for item in list_product_version_records(
            current_store,
            product_id,
            active_only=False,
        )
        if item.get("id") is not None
    }
    ensure_unique_value(
        versions_for_product,
        field="code",
        value=code,
        conflict_code="PRODUCT_VERSION_CODE_EXISTS",
        message="Product version code already exists",
        scope={"product_id": product_id},
    )
    version = {
        "id": version_id,
        "product_id": product_id,
        "code": code,
        "name": name,
        "description": payload.description,
        "status": payload.status,
        "start_date": payload.start_date,
        "release_date": payload.release_date,
        "scope_version": 1,
    }
    audit_event = record_audit_event(
        current_store,
        event_type="product_version.created",
        actor_id=user["id"],
        subject_type="product_version",
        subject_id=version_id,
    )
    save_product_config_record(
        current_store,
        "product_versions",
        version,
        audit_event=audit_event,
    )
    return envelope(version, get_trace_id(request))


@router.post("/api/product-versions/{version_id}/advance-status")
def advance_product_version_status(
    version_id: str,
    request: Request,
    payload: ProductVersionAdvanceStatusRequest,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_write_store(store(request))
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    from_status = version.get("status", "planning")
    target_status = payload.target_status
    validate_version_status_transition(from_status, target_status)
    if not payload.preview_only:
        from app.services.rd_git_delivery import (
            require_rd_delivery_finalization_for_version_transition,
        )

        require_rd_delivery_finalization_for_version_transition(
            current_store,
            from_status=from_status,
            target_status=target_status,
            version_id=version_id,
        )
    impact = build_version_advance_impact(
        current_store,
        target_status=target_status,
        version_id=version_id,
    )
    blocked_requirements = impact["blocked_requirements"]
    if (
        not payload.preview_only
        and blocked_requirements
        and (target_status == "released" or not payload.force)
    ):
        raise api_error(
            409,
            "PRODUCT_VERSION_STATUS_BLOCKED",
            "Version has requirements that block this status transition",
        )

    response_version = version
    if not payload.preview_only:
        now = datetime.now(UTC).isoformat()
        response_version = {
            **version,
            "status": target_status,
            "updated_at": now,
        }
        for item in impact["updated_requirements"]:
            requirement = get_requirement_record(current_store, item["id"])
            if requirement is None:
                continue
            updated_requirement = {
                **requirement,
                "status": item["to_status"],
                "updated_at": now,
            }
            requirement_audit_event = record_audit_event(
                current_store,
                event_type="requirement.updated",
                actor_id=user["id"],
                subject_type="requirement",
                subject_id=item["id"],
                payload={
                    "from_status": item["from_status"],
                    "operation": "version_status_advance",
                    "product_id": version["product_id"],
                    "reason": payload.reason,
                    "to_status": item["to_status"],
                    "version_id": version_id,
                    "version_status_from": from_status,
                    "version_status_to": target_status,
                },
            )
            save_requirement_record(
                current_store,
                updated_requirement,
                audit_event=requirement_audit_event,
            )
        version_audit_event = record_audit_event(
            current_store,
            event_type="product_version.status_advanced",
            actor_id=user["id"],
            subject_type="product_version",
            subject_id=version_id,
            payload={
                "blocked_requirements": blocked_requirements,
                "force": payload.force,
                "from_status": from_status,
                "reason": payload.reason,
                "target_status": target_status,
                "unchanged_requirements": impact["unchanged_requirements"],
                "updated_requirements": impact["updated_requirements"],
            },
        )
        save_product_config_record(
            current_store,
            "product_versions",
            response_version,
            audit_event=version_audit_event,
        )

    return envelope(
        {
            **impact,
            "force": payload.force,
            "from_status": from_status,
            "preview_only": payload.preview_only,
            "target_status": target_status,
            "version": product_version_summary_projection(response_version, current_store),
        },
        get_trace_id(request),
    )


@router.patch("/api/product-versions/{version_id}")
def patch_product_version(
    version_id: str,
    request: Request,
    payload: ProductVersionPatchRequest,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_record_write_store(store(request))
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    updates = payload_updates(payload)
    if "name" in updates:
        updates["name"] = ensure_non_blank(updates["name"], "name")
    if "code" in updates:
        updates["code"] = ensure_non_blank(updates["code"], "code")
        versions_for_product = {
            str(item["id"]): dict(item)
            for item in list_product_version_records(
                current_store,
                str(version["product_id"]),
                active_only=False,
            )
            if item.get("id") is not None
        }
        ensure_unique_value(
            versions_for_product,
            field="code",
            value=updates["code"],
            conflict_code="PRODUCT_VERSION_CODE_EXISTS",
            message="Product version code already exists",
            exclude_id=version_id,
            scope={"product_id": version["product_id"]},
        )
    if "status" in updates:
        ensure_enum(updates["status"], VERSION_STATUSES, "product version status")
        if updates["status"] != version.get("status"):
            raise api_error(
                409,
                "PRODUCT_VERSION_STATUS_ADVANCE_REQUIRED",
                "Use the version status advance endpoint to change delivery status",
            )
    version = {**version, **updates}
    audit_event = record_audit_event(
        current_store,
        event_type="product_version.updated",
        actor_id=user["id"],
        subject_type="product_version",
        subject_id=version_id,
    )
    save_product_config_record(
        current_store,
        "product_versions",
        version,
        audit_event=audit_event,
    )
    return envelope(version, get_trace_id(request))


@router.delete("/api/product-versions/{version_id}")
def delete_product_version(
    version_id: str,
    request: Request,
    user: dict[str, Any] = CurrentUser,
) -> dict[str, Any]:
    require_any_permission_or_roles(user, {PRODUCT_MANAGE_PERMISSION}, VERSION_MANAGE_ROLES)
    current_store = product_config_record_write_store(store(request))
    version = get_product_version_record(current_store, version_id)
    if version is None:
        raise api_error(404, "NOT_FOUND", "Product version not found")
    _ensure_version_scope(user, version)
    if product_version_has_related_records(current_store, version_id):
        raise api_error(409, "RESOURCE_IN_USE", "Product version still has related records")
    audit_event = record_audit_event(
        current_store,
        event_type="product_version.deleted",
        actor_id=user["id"],
        subject_type="product_version",
        subject_id=version_id,
    )
    delete_product_config_record(
        current_store,
        "product_versions",
        version_id,
        audit_event=audit_event,
    )
    return envelope({"deleted": True, "id": version_id}, get_trace_id(request))
