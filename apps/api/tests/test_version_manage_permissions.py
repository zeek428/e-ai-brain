"""迭代版本维护权限回归。

覆盖：
- 产品负责人（product_owner）与研发负责人（rd_owner）可在授权产品内创建/维护迭代版本。
- 测试负责人（test_owner）只能读版本，不能创建、编辑、推进或删除迭代版本。
- 授权范围之外的产品仍被拒绝，避免权限扩大绕过产品范围。
"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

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


def create_scoped_user(
    headers: dict[str, str],
    *,
    role_code: str,
    product_id: str,
) -> dict[str, str]:
    suffix = uuid4().hex[:8]
    username = f"{role_code}-version-{suffix}@example.com"
    password = "Password@123"
    created = client.post(
        "/api/users",
        json={
            "display_name": f"{role_code} Version {suffix}",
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
    return auth_headers(username, password)


def test_rd_owner_and_product_owner_can_create_iteration_version():
    app.state.store.reset()
    headers = auth_headers()
    product = client.post(
        "/api/products",
        json={"code": "ver-product", "name": "版本产品"},
        headers=headers,
    ).json()["data"]

    for role_code in ("product_owner", "rd_owner"):
        role_headers = create_scoped_user(headers, product_id=product["id"], role_code=role_code)
        response = client.post(
            f"/api/products/{product['id']}/versions",
            json={"code": f"v-{role_code}", "name": f"{role_code} 版本", "status": "planning"},
            headers=role_headers,
        )
        assert response.status_code == 200, response.text
        version = response.json()["data"]
        assert version["code"] == f"v-{role_code}"

        advanced = client.post(
            f"/api/product-versions/{version['id']}/advance-status",
            json={"force": False, "preview_only": True, "target_status": "active"},
            headers=role_headers,
        )
        assert advanced.status_code == 200, advanced.text


def test_test_owner_cannot_create_or_mutate_iteration_version():
    app.state.store.reset()
    headers = auth_headers()
    product = client.post(
        "/api/products",
        json={"code": "ver-denied", "name": "版本拒绝产品"},
        headers=headers,
    ).json()["data"]
    version = client.post(
        f"/api/products/{product['id']}/versions",
        json={"code": "v1", "name": "v1", "status": "planning"},
        headers=headers,
    ).json()["data"]
    test_owner_headers = create_scoped_user(
        headers,
        product_id=product["id"],
        role_code="test_owner",
    )

    denied_create = client.post(
        f"/api/products/{product['id']}/versions",
        json={"code": "v2", "name": "测试负责人版本", "status": "planning"},
        headers=test_owner_headers,
    )
    assert denied_create.status_code == 403
    assert denied_create.json()["detail"]["code"] == "FORBIDDEN"

    denied_advance = client.post(
        f"/api/product-versions/{version['id']}/advance-status",
        json={"force": False, "preview_only": True, "target_status": "active"},
        headers=test_owner_headers,
    )
    assert denied_advance.status_code == 403

    denied_update = client.patch(
        f"/api/product-versions/{version['id']}",
        json={"name": "改名"},
        headers=test_owner_headers,
    )
    assert denied_update.status_code == 403

    denied_delete = client.delete(
        f"/api/product-versions/{version['id']}",
        headers=test_owner_headers,
    )
    assert denied_delete.status_code == 403

    readable = client.get(
        "/api/product-versions",
        headers=test_owner_headers,
    )
    assert readable.status_code == 200
    assert any(item["id"] == version["id"] for item in readable.json()["data"]["items"])


def test_version_writes_stay_outside_product_scope():
    app.state.store.reset()
    headers = auth_headers()
    owned_product = client.post(
        "/api/products",
        json={"code": "ver-scope-a", "name": "版本范围A"},
        headers=headers,
    ).json()["data"]
    other_product = client.post(
        "/api/products",
        json={"code": "ver-scope-b", "name": "版本范围B"},
        headers=headers,
    ).json()["data"]
    rd_owner_headers = create_scoped_user(
        headers,
        product_id=owned_product["id"],
        role_code="rd_owner",
    )

    denied = client.post(
        f"/api/products/{other_product['id']}/versions",
        json={"code": "v-out", "name": "范围外版本", "status": "planning"},
        headers=rd_owner_headers,
    )
    assert denied.status_code in {403, 404}
