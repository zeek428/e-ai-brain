"""测试负责人 / 测试人员在授权产品范围内的写入口权限回归。

覆盖：
- 登录响应返回 permissions / scope_summary，前端可据此判断页面入口。
- test_owner 可在授权产品创建需求、登记并更新 Bug。
- tester 可在授权产品登记 Bug，但不能创建需求。
- 授权范围之外的产品仍被拒绝，避免权限扩大绕过产品范围。
"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.core.users import MemoryUserRepository
from app.main import app
from tests.user_invitation_helpers import complete_password_setup

client = TestClient(app)


def auth_headers(username: str = "admin@example.com", password: str = "admin123") -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_product(headers: dict[str, str], *, code: str, name: str) -> dict[str, str]:
    product = client.post(
        "/api/products",
        json={"code": code, "name": name},
        headers=headers,
    )
    assert product.status_code == 200, product.text
    return product.json()["data"]


def create_scoped_user(
    headers: dict[str, str],
    *,
    role_code: str,
    product_id: str,
) -> tuple[dict[str, str], str, str]:
    suffix = uuid4().hex[:8]
    username = f"{role_code}-write-{suffix}@example.com"
    password = "Password@123"
    created = client.post(
        "/api/users",
        json={
            "display_name": f"{role_code} Writer {suffix}",
            "roles": [role_code],
            "status": "active",
            "username": username,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    user = created.json()["data"]
    complete_password_setup(client, user["id"], password)
    scoped = client.put(
        f"/api/users/{user['id']}/scopes",
        json={
            "scopes": [
                {
                    "access_level": "write",
                    "scope_id": product_id,
                    "scope_type": "product",
                }
            ]
        },
        headers=headers,
    )
    assert scoped.status_code == 200, scoped.text
    return auth_headers(username, password), user["id"], username


def test_login_response_includes_permission_snapshot():
    response = client.post(
        "/api/auth/login",
        json={"username": "admin@example.com", "password": "admin123"},
    )
    assert response.status_code == 200, response.text
    user = response.json()["data"]["user"]
    assert "permissions" in user
    assert "system.roles.manage" in user["permissions"]
    assert "scope_summary" in user


def test_test_owner_can_create_requirement_and_manage_bug_within_product_scope():
    app.state.store.reset()
    headers = auth_headers()
    product = create_product(headers, code="qa-product", name="测试产品")
    version = client.post(
        f"/api/products/{product['id']}/versions",
        json={"code": "v1", "name": "v1", "status": "active"},
        headers=headers,
    ).json()["data"]
    module = client.post(
        f"/api/products/{product['id']}/modules",
        json={"code": "core", "name": "核心模块"},
        headers=headers,
    ).json()["data"]
    test_owner_headers, _, _ = create_scoped_user(
        headers,
        role_code="test_owner",
        product_id=product["id"],
    )

    requirement = client.post(
        "/api/requirements",
        json={
            "content": "测试负责人登记测试需求。",
            "product_id": product["id"],
            "title": "测试负责人可创建需求",
            "version_id": version["id"],
        },
        headers=test_owner_headers,
    )
    assert requirement.status_code == 200, requirement.text

    bug = client.post(
        "/api/bugs",
        json={
            "description": "测试负责人登记缺陷。",
            "module_code": module["code"],
            "product_id": product["id"],
            "severity": "major",
            "source": "manual_test",
            "title": "测试负责人可登记 Bug",
            "version_id": version["id"],
        },
        headers=test_owner_headers,
    )
    assert bug.status_code == 200, bug.text
    bug_id = bug.json()["data"]["id"]

    updated = client.patch(
        f"/api/bugs/{bug_id}",
        json={"status": "triaged", "assignee": "user_tester"},
        headers=test_owner_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["status"] == "triaged"


def test_tester_can_register_bug_but_cannot_create_requirement():
    app.state.store.reset()
    headers = auth_headers()
    product = create_product(headers, code="qa-tester", name="测试人员产品")
    version = client.post(
        f"/api/products/{product['id']}/versions",
        json={"code": "v1", "name": "v1", "status": "active"},
        headers=headers,
    ).json()["data"]
    tester_headers, _, _ = create_scoped_user(
        headers,
        role_code="tester",
        product_id=product["id"],
    )

    bug = client.post(
        "/api/bugs",
        json={
            "description": "测试人员登记缺陷。",
            "product_id": product["id"],
            "severity": "major",
            "source": "manual_test",
            "title": "测试人员可登记 Bug",
            "version_id": version["id"],
        },
        headers=tester_headers,
    )
    assert bug.status_code == 200, bug.text

    requirement = client.post(
        "/api/requirements",
        json={
            "content": "测试人员不应能创建需求。",
            "product_id": product["id"],
            "title": "测试人员创建需求应被拒绝",
        },
        headers=tester_headers,
    )
    assert requirement.status_code == 403
    assert requirement.json()["detail"]["code"] == "FORBIDDEN"


def test_test_owner_cannot_write_outside_product_scope():
    app.state.store.reset()
    headers = auth_headers()
    product = create_product(headers, code="qa-scope-a", name="范围产品A")
    other_product = create_product(headers, code="qa-scope-b", name="范围产品B")
    test_owner_headers, _, _ = create_scoped_user(
        headers,
        role_code="test_owner",
        product_id=product["id"],
    )

    denied_requirement = client.post(
        "/api/requirements",
        json={
            "content": "越权创建需求。",
            "product_id": other_product["id"],
            "title": "范围外创建需求",
        },
        headers=test_owner_headers,
    )
    assert denied_requirement.status_code in {403, 404}

    denied_bug = client.post(
        "/api/bugs",
        json={
            "description": "越权登记缺陷。",
            "product_id": other_product["id"],
            "severity": "major",
            "source": "manual_test",
            "title": "范围外登记 Bug",
        },
        headers=test_owner_headers,
    )
    assert denied_bug.status_code in {403, 404}


def test_test_owner_login_exposes_write_permissions(monkeypatch):
    app.state.store.reset()
    headers = auth_headers()
    product = create_product(headers, code="qa-login", name="登录权限产品")
    _, user_id, username = create_scoped_user(
        headers,
        role_code="test_owner",
        product_id=product["id"],
    )
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": "Password@123"},
    )
    assert response.status_code == 200, response.text
    permissions = set(response.json()["data"]["user"]["permissions"])
    assert {"bug.manage", "requirement.create", "requirement.read", "product.read"} <= permissions
    assert response.json()["data"]["user"]["id"] == user_id
