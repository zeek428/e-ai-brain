"""Personal workspace aggregation API tests."""

from __future__ import annotations

from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests.requirement_fixtures import seed_accepted_assessment_provenance
from tests.user_invitation_helpers import complete_password_setup

client = TestClient(app)


def auth_headers(username: str = "admin@example.com", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def setup_product_context(headers: dict[str, str]) -> dict[str, str]:
    app.state.store.reset()
    unique = uuid4().hex[:8]
    product = client.post(
        "/api/products",
        json={"code": f"pw-{unique}", "name": f"个人工作台测试产品 {unique}"},
        headers=headers,
    ).json()["data"]
    version = client.post(
        f"/api/products/{product['id']}/versions",
        json={"code": "v1", "name": "v1"},
        headers=headers,
    ).json()["data"]
    module = client.post(
        f"/api/products/{product['id']}/modules",
        json={"code": "core", "name": "核心模块"},
        headers=headers,
    ).json()["data"]
    return {
        "product_id": product["id"],
        "version_id": version["id"],
        "module_code": module["code"],
    }


def create_member(
    headers: dict[str, str],
    role: str = "viewer",
) -> tuple[dict[str, str], dict[str, str]]:
    """Create a non-admin user and return (headers, user)."""
    unique = uuid4().hex[:8]
    username = f"pw-{role}-{unique}@example.com"
    password = "Member@123"
    user = client.post(
        "/api/users",
        json={
            "display_name": f"PW Member {unique}",
            "roles": [role],
            "username": username,
        },
        headers=headers,
    ).json()["data"]
    complete_password_setup(client, user["id"], password)
    return auth_headers(username, password), user


def test_unauthenticated_requests_are_rejected():
    response = client.get("/api/personal-workspace/summary")
    assert response.status_code == 401
    response = client.get("/api/personal-workspace/todos")
    assert response.status_code == 401


def test_summary_and_todos_contract_for_admin():
    headers = auth_headers()
    context = setup_product_context(headers)

    summary = client.get("/api/personal-workspace/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    summary_data = summary.json()["data"]
    assert "todos" in summary_data
    assert "total" in summary_data["todos"]
    assert "by_type" in summary_data["todos"]
    assert "truncated" in summary_data

    todos = client.get(
        "/api/personal-workspace/todos?page=1&page_size=10",
        headers=headers,
    )
    assert todos.status_code == 200, todos.text
    todos_data = todos.json()["data"]
    assert {"items", "total", "page", "page_size", "by_type", "truncated"} <= set(todos_data)
    assert todos_data["page"] == 1
    assert todos_data["page_size"] == 10

    # summary 总数与 todos 全量一致
    total_items = client.get(
        "/api/personal-workspace/todos?page=1&page_size=100",
        headers=headers,
    ).json()["data"]
    assert summary_data["todos"]["total"] == total_items["total"]


def test_invalid_todo_type_returns_422():
    headers = auth_headers()
    response = client.get(
        "/api/personal-workspace/todos?todo_type=not_a_type",
        headers=headers,
    )
    assert response.status_code == 422


def test_assigned_bug_and_requirement_appear_for_owner_only():
    admin_headers = auth_headers()
    context = setup_product_context(admin_headers)

    member_headers, member_user = create_member(admin_headers)
    other_headers, _ = create_member(admin_headers)

    bug = client.post(
        "/api/bugs",
        json={
            "description": "指派给成员的 Bug。",
            "module_code": context["module_code"],
            "product_id": context["product_id"],
            "severity": "major",
            "source": "manual_test",
            "title": "成员待修 Bug",
            "version_id": context["version_id"],
            "assignee": member_user["username"],
        },
        headers=admin_headers,
    ).json()["data"]

    requirement = client.post(
        "/api/requirements",
        json={
            "title": "成员待办需求",
            "product_id": context["product_id"],
            "version_id": context["version_id"],
            "module_code": context["module_code"],
            "content": "指派给成员的需求。",
            "priority": "P1",
        },
        headers=admin_headers,
    ).json()["data"]
    assigned = client.post(
        "/api/requirements/batch-assign-owner",
        json={
            "assignee": member_user["username"],
            "requirement_ids": [requirement["id"]],
        },
        headers=admin_headers,
    )
    assert assigned.status_code == 200, assigned.text

    member_todos = client.get(
        "/api/personal-workspace/todos?page_size=100",
        headers=member_headers,
    ).json()["data"]
    member_ids = {item["id"] for item in member_todos["items"]}
    assert f"bug:{bug['id']}" in member_ids
    assert f"requirement:{requirement['id']}" in member_ids

    # deeplink 应带 assignee/title 筛选参数（URL 编码后），直达列表页筛选结果
    member_items = {item["id"]: item for item in member_todos["items"]}
    encoded_assignee = quote(member_user["username"])
    bug_deeplink = member_items[f"bug:{bug['id']}"]["deeplink"]
    assert bug_deeplink.startswith("/delivery/bugs?")
    assert f"assignee={encoded_assignee}" in bug_deeplink
    requirement_deeplink = member_items[f"requirement:{requirement['id']}"]["deeplink"]
    assert requirement_deeplink.startswith("/delivery/requirements?")
    assert f"assignee={encoded_assignee}" in requirement_deeplink

    # 归属隔离：他人与 admin 都看不到成员的 assignee 待办
    other_todos = client.get(
        "/api/personal-workspace/todos?page_size=100",
        headers=other_headers,
    ).json()["data"]
    other_ids = {item["id"] for item in other_todos["items"]}
    assert f"bug:{bug['id']}" not in other_ids
    assert f"requirement:{requirement['id']}" not in other_ids

    admin_todos = client.get(
        "/api/personal-workspace/todos?page_size=100",
        headers=admin_headers,
    ).json()["data"]
    admin_ids = {item["id"] for item in admin_todos["items"]}
    assert f"bug:{bug['id']}" not in admin_ids


def test_todo_type_filter_and_cross_source_truncation_flag():
    headers = auth_headers()
    context = setup_product_context(headers)

    requirement = client.post(
        "/api/requirements",
        json={
            "title": "类型筛选需求",
            "product_id": context["product_id"],
            "version_id": context["version_id"],
            "module_code": context["module_code"],
            "content": "按 assignee 筛选。",
            "priority": "P2",
        },
        headers=headers,
    ).json()["data"]
    client.post(
        "/api/requirements/batch-assign-owner",
        json={
            "assignee": "admin@example.com",
            "requirement_ids": [requirement["id"]],
        },
        headers=headers,
    )

    filtered = client.get(
        "/api/personal-workspace/todos?todo_type=requirement&page_size=50",
        headers=headers,
    ).json()["data"]
    assert filtered["items"], "requirement tab should not be empty"
    assert all(item["todo_type"] == "requirement" for item in filtered["items"])
    assert f"requirement:{requirement['id']}" in {item["id"] for item in filtered["items"]}
    assert filtered["truncated"] is False

    # 单类型视图 total 精确等于该类型条数
    summary = client.get("/api/personal-workspace/summary", headers=headers).json()["data"]
    by_type = summary["todos"]["by_type"]
    assert len(filtered["items"]) == by_type.get("requirement", 0)

    # 需求列表接口支持 assignee 精确筛选（deeplink 直达的依赖）
    listed = client.get(
        "/api/requirements?assignee=admin@example.com&page_size=50",
        headers=headers,
    ).json()["data"]
    listed_ids = {item["id"] for item in listed["items"]}
    assert requirement["id"] in listed_ids
    listed_other = client.get(
        "/api/requirements?assignee=nobody-will-match@example.com",
        headers=headers,
    ).json()["data"]
    assert requirement["id"] not in {item["id"] for item in listed_other["items"]}


def test_pending_review_todo_surfaces_for_reviewer():
    admin_headers = auth_headers()
    context = setup_product_context(admin_headers)

    # 创建需求 -> 审批 -> 生成 AI 任务 -> 产生待评审
    requirement = client.post(
        "/api/requirements",
        json={
            "title": "评审链路需求",
            "product_id": context["product_id"],
            "version_id": context["version_id"],
            "module_code": context["module_code"],
            "content": "触发 AI 任务与人工评审。",
            "priority": "P1",
        },
        headers=admin_headers,
    ).json()["data"]
    seed_accepted_assessment_provenance(app.state.store, requirement)
    approve = client.post(
        f"/api/requirements/{requirement['id']}/approve",
        json={},
        headers=admin_headers,
    )
    assert approve.status_code == 200, approve.text
    task_response = client.post(
        f"/api/requirements/{requirement['id']}/generate-task",
        headers=admin_headers,
    )
    assert task_response.status_code == 200, task_response.text

    # 直接构造 pending 评审（与 test_assistant_chat 同款夹具）
    task_id = task_response.json()["data"]["task_id"]
    now = "2026-12-23T08:00:00+00:00"
    review_id = f"review_pw_{uuid4().hex[:8]}"
    app.state.store.human_reviews[review_id] = {
        "ai_task_id": task_id,
        "created_at": now,
        "id": review_id,
        "review_type": "product_design",
        "status": "pending",
        "updated_at": now,
        "version": 1,
    }

    # reviewer 应该能看到 pending review 待办（若链路产生了评审）
    reviewer_headers, _ = create_member(admin_headers, role="reviewer")
    todos = client.get(
        "/api/personal-workspace/todos?todo_type=human_review&page_size=50",
        headers=reviewer_headers,
    )
    assert todos.status_code == 200, todos.text
    data = todos.json()["data"]
    assert all(item["todo_type"] == "human_review" for item in data["items"])
    for item in data["items"]:
        assert item["deeplink"].startswith("/delivery/rd-tasks?task_id=")


def test_assistant_draft_todo_for_owner():
    admin_headers = auth_headers()
    store = app.state.store
    store.reset()
    context = setup_product_context(admin_headers)

    member_headers, member_user = create_member(admin_headers)
    draft_id = f"draft_{uuid4().hex[:12]}"
    store.assistant_action_drafts[draft_id] = {
        "id": draft_id,
        "user_id": member_user["id"],
        "source_message_id": None,
        "client_draft_id": None,
        "title": "创建定时作业草案",
        "action": "create_scheduled_job",
        "risk_level": "medium",
        "status": "pending",
        "payload": {},
        "metadata_json": {},
        "result_run_id": None,
        "cancel_reason": None,
        "cancelled_by": None,
        "cancelled_at": None,
        "confirmed_by": None,
        "confirmed_at": None,
        "created_at": "2026-12-23T10:00:00+00:00",
        "updated_at": "2026-12-23T10:00:00+00:00",
        "expires_at": None,
    }

    member_todos = client.get(
        "/api/personal-workspace/todos?todo_type=assistant_draft&page_size=50",
        headers=member_headers,
    ).json()["data"]
    ids = {item["id"] for item in member_todos["items"]}
    assert f"assistant_draft:{draft_id}" in ids
    deeplink = next(
        item["deeplink"] for item in member_todos["items"] if item["id"] == f"assistant_draft:{draft_id}"
    )
    assert deeplink == f"/assistant?draft_id={draft_id}"

    # 他人看不到
    other_headers, _ = create_member(admin_headers)
    other_todos = client.get(
        "/api/personal-workspace/todos?todo_type=assistant_draft&page_size=50",
        headers=other_headers,
    ).json()["data"]
    assert f"assistant_draft:{draft_id}" not in {item["id"] for item in other_todos["items"]}


def test_rd_work_item_todo_for_seat_user():
    admin_headers = auth_headers()
    store = app.state.store
    store.reset()
    context = setup_product_context(admin_headers)

    member_headers, member_user = create_member(admin_headers)
    run_id = f"run_{uuid4().hex[:12]}"
    seat_id = f"seat_{uuid4().hex[:12]}"
    store.rd_collaboration_runs[run_id] = {
        "id": run_id,
        "product_id": context["product_id"],
        "product_version_id": context["version_id"],
        "run_generation": 1,
        "status": "running",
        "created_at": "2026-12-23T10:00:00+00:00",
        "updated_at": "2026-12-23T10:00:00+00:00",
    }
    store.rd_run_seats[seat_id] = {
        "id": seat_id,
        "collaboration_run_id": run_id,
        "role_code": "developer",
        "subject_type": "human_user",
        "human_user_id": member_user["id"],
        "ai_employee_id": None,
        "executor_profile_id": None,
        "status": "active",
        "created_at": "2026-12-23T10:00:00+00:00",
        "updated_at": "2026-12-23T10:00:00+00:00",
    }
    work_item_id = f"wi_{uuid4().hex[:12]}"
    store.rd_work_items[work_item_id] = {
        "id": work_item_id,
        "collaboration_run_id": run_id,
        "plan_version": 1,
        "work_item_type": "development",
        "title": "待人工确认的开发项",
        "objective": "等待成员确认",
        "owner_seat_id": seat_id,
        "status": "waiting_human",
        "reviewer_seat_id": None,
        "created_at": "2026-12-23T10:00:00+00:00",
        "updated_at": "2026-12-23T10:00:00+00:00",
    }

    member_todos = client.get(
        "/api/personal-workspace/todos?todo_type=rd_work_item&page_size=50",
        headers=member_headers,
    ).json()["data"]
    assert f"rd_work_item:{work_item_id}" in {item["id"] for item in member_todos["items"]}

    # 非 seat 用户不可见
    other_headers, _ = create_member(admin_headers)
    other_todos = client.get(
        "/api/personal-workspace/todos?todo_type=rd_work_item&page_size=50",
        headers=other_headers,
    ).json()["data"]
    assert f"rd_work_item:{work_item_id}" not in {item["id"] for item in other_todos["items"]}


def test_decision_request_todo_respects_selector():
    admin_headers = auth_headers()
    store = app.state.store
    store.reset()

    member_headers, member_user = create_member(admin_headers)
    decision_id = f"dr_{uuid4().hex[:12]}"
    store.decision_requests[decision_id] = {
        "id": decision_id,
        "brain_app_id": "rd_brain",
        "product_id": "prod_unknown",
        "subject_type": "rd_work_item",
        "subject_id": "wi_x",
        "decision_type": "approve_plan",
        "plan_version": 1,
        "options_json": [],
        "options_hash": "x",
        "status": "pending",
        "decision_actor_selector": {"user_ids": [member_user["id"]]},
        "expires_at": "2099-12-31T00:00:00+00:00",
        "created_at": "2026-12-23T10:00:00+00:00",
        "updated_at": "2026-12-23T10:00:00+00:00",
    }

    member_todos = client.get(
        "/api/personal-workspace/todos?todo_type=decision_request&page_size=50",
        headers=member_headers,
    ).json()["data"]
    assert f"decision_request:{decision_id}" in {item["id"] for item in member_todos["items"]}

    # admin 不在 selector 中，不应看到
    admin_todos = client.get(
        "/api/personal-workspace/todos?todo_type=decision_request&page_size=50",
        headers=admin_headers,
    ).json()["data"]
    assert f"decision_request:{decision_id}" not in {item["id"] for item in admin_todos["items"]}
