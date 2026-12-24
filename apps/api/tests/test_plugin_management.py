import base64
import hashlib
import json
import subprocess
import sys
import zipfile
from copy import deepcopy
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi.testclient import TestClient

import app.services.plugin_dingtalk_operations as plugin_dingtalk_operations
import app.services.plugin_invocation_runtime as plugin_invocation_runtime
import app.services.plugins as plugin_services
import app.services.scheduled_job_ai_processing as scheduled_job_ai_processing_service
from app.main import app
from app.services.ai_executor_runners import (
    list_ai_executor_runners_response,
    list_ai_executor_tasks_response,
)
from app.services.internal_data_sources import (
    INTERNAL_DATA_SOURCE_DEFAULT_TYPES,
    internal_data_source_source_options,
    read_internal_data_source,
)
from app.services.plugin_result_mapping import (
    json_path_value,
    records_imported_from_mapping,
    result_mapping_hits,
    result_write_preview,
)
from app.services.plugins import (
    list_plugin_actions_response,
    list_plugin_connections_response,
    list_plugin_invocation_logs_response,
    resolve_action_request_config,
    resolve_plugin_request_config,
)
from app.services.scheduled_jobs import resolve_plugin_input_mapping

client = TestClient(app)
ADMIN_SERVICE_USER = {"id": "user_admin", "permissions": ["system.admin"], "roles": ["admin"]}
SCOPED_PLUGIN_MANAGER_USER = {
    "id": "user_scoped_plugin_manager",
    "permissions": ["system.plugins.manage"],
    "roles": [],
    "scope_summary": [
        {"access_level": "read", "scope_id": "product_sql", "scope_type": "product"},
    ],
}


class FakePluginPagingRepository:
    def __init__(self) -> None:
        self.connection_count_kwargs: dict | None = None
        self.connection_page_kwargs: dict | None = None
        self.action_count_kwargs: dict | None = None
        self.action_page_kwargs: dict | None = None
        self.invocation_log_count_kwargs: dict | None = None
        self.invocation_log_page_kwargs: dict | None = None
        self.result_write_record_count_kwargs: dict | None = None
        self.result_write_record_page_kwargs: dict | None = None
        self.ai_executor_runner_count_kwargs: dict | None = None
        self.ai_executor_runner_page_kwargs: dict | None = None
        self.ai_executor_task_count_kwargs: dict | None = None
        self.ai_executor_task_page_kwargs: dict | None = None

    def list_plugins(self, **_kwargs):
        return []

    def list_plugin_connections(self, **_kwargs):
        raise AssertionError("full plugin connection list should not be used")

    def list_plugin_actions(self, **_kwargs):
        raise AssertionError("full plugin action list should not be used")

    def list_plugin_invocation_logs(self, **_kwargs):
        raise AssertionError("full plugin invocation log list should not be used")

    def list_scheduled_job_runs(self, **_kwargs):
        raise AssertionError("full scheduled job run list should not be used")

    def list_ai_executor_tasks(self, **_kwargs):
        raise AssertionError("full AI executor task list should not be used")

    def list_ai_executor_runners(self, **_kwargs):
        raise AssertionError("full AI executor runner list should not be used")

    def count_plugin_connections(self, **kwargs):
        self.connection_count_kwargs = kwargs
        return 2

    def list_plugin_connections_page(self, **kwargs):
        self.connection_page_kwargs = kwargs
        return [
            {
                "auth_config": {"token": "secret"},
                "auth_type": "bearer",
                "created_at": "2026-06-24T01:00:00+00:00",
                "created_by": "user_admin",
                "endpoint_url": "https://gitlab.example.com",
                "environment": "prod",
                "id": "plugin_connection_sql",
                "max_retries": 1,
                "name": "GitLab Prod",
                "plugin_code": "gitlab",
                "plugin_id": "plugin_gitlab",
                "plugin_name": "GitLab",
                "request_config": {},
                "status": "active",
                "timeout_seconds": 30,
                "updated_at": "2026-06-24T01:00:00+00:00",
            }
        ]

    def count_plugin_actions(self, **kwargs):
        self.action_count_kwargs = kwargs
        return 3

    def list_plugin_actions_page(self, **kwargs):
        self.action_page_kwargs = kwargs
        return [
            {
                "action_type": "http_request",
                "code": "fetch_repo",
                "connection_id": "plugin_connection_sql",
                "created_at": "2026-06-24T01:00:00+00:00",
                "created_by": "user_admin",
                "description": "Fetch repository metadata",
                "id": "plugin_action_sql",
                "input_schema": {},
                "name": "Fetch Repo",
                "output_schema": {},
                "plugin_id": "plugin_gitlab",
                "request_config": {},
                "requires_human_review": False,
                "result_mapping": {},
                "status": "active",
                "updated_at": "2026-06-24T01:00:00+00:00",
            }
        ]

    def count_plugin_invocation_logs(self, **kwargs):
        self.invocation_log_count_kwargs = kwargs
        return 4

    def list_plugin_invocation_logs_page(self, **kwargs):
        self.invocation_log_page_kwargs = kwargs
        return [
            {
                "action_id": "plugin_action_sql",
                "connection_id": "plugin_connection_sql",
                "created_at": "2026-06-24T01:00:00+00:00",
                "created_by": "user_admin",
                "error_code": None,
                "error_message": None,
                "id": "plugin_invocation_log_sql",
                "latency_ms": 42,
                "plugin_id": "plugin_gitlab",
                "request_summary": {"request_preview": {"headers": {"Authorization": "***"}}},
                "response_summary": {"json": {"rows": 1}},
                "scheduled_job_id": "scheduled_job_sql",
                "scheduled_job_run_id": "scheduled_run_sql",
                "status": "succeeded",
                "trace_id": "trace_sql",
                "trigger_type": "scheduled_job",
                "updated_at": "2026-06-24T01:00:00+00:00",
            }
        ]

    def count_result_write_records(self, **kwargs):
        self.result_write_record_count_kwargs = kwargs
        return 7

    def list_result_write_records_page(self, **kwargs):
        self.result_write_record_page_kwargs = kwargs
        return [
            {
                "created_at": "2026-06-24T01:00:00+00:00",
                "feedback": {"delivery_id": "mail_001"},
                "id": "result_write_record_sql",
                "plugin_action_id": "plugin_action_sql",
                "plugin_code": "email",
                "plugin_connection_id": "plugin_connection_sql",
                "plugin_id": "plugin_email",
                "plugin_invocation_log_id": "plugin_invocation_log_sql",
                "preview": {"write_target": "email_notifications"},
                "records_imported": "2",
                "scheduled_job_id": "scheduled_job_sql",
                "scheduled_job_name": "Weekly Digest",
                "scheduled_job_run_id": "scheduled_run_sql",
                "source_type": "scheduled_job_run",
                "status": "succeeded",
                "summary_fields": {"delivery_id": "mail_001"},
                "updated_at": "2026-06-24T01:00:00+00:00",
                "write_target": "email_notifications",
                "write_target_label": None,
            }
        ]

    def count_ai_executor_runners(self, **kwargs):
        self.ai_executor_runner_count_kwargs = kwargs
        return 2

    def list_ai_executor_runners_page(self, **kwargs):
        self.ai_executor_runner_page_kwargs = kwargs
        return [
            {
                "created_at": "2026-06-24T01:00:00+00:00",
                "created_by": "user_admin",
                "endpoint_url": "runner://local",
                "executor_types": ["codex"],
                "heartbeat_timeout_seconds": 120,
                "id": "ai_executor_runner_repo_page",
                "last_heartbeat_at": "2026-06-24T01:01:00+00:00",
                "max_concurrent_tasks": 1,
                "metadata": {},
                "name": "Repo Page Runner",
                "protocol": "runner_polling",
                "status": "active",
                "token_hash": "token-hash",
                "token_rotated_at": None,
                "token_version": 1,
                "updated_at": "2026-06-24T01:02:00+00:00",
                "workspace_roots": ["/workspace"],
            }
        ]

    def count_ai_executor_tasks(self, **kwargs):
        self.ai_executor_task_count_kwargs = kwargs
        return 3

    def list_ai_executor_tasks_page(self, **kwargs):
        self.ai_executor_task_page_kwargs = kwargs
        return [
            {
                "ai_task_id": "ai_task_001",
                "claimed_at": None,
                "created_at": "2026-06-24T01:00:00+00:00",
                "created_by": "user_admin",
                "error_code": None,
                "error_message": None,
                "executor_type": "codex",
                "finished_at": None,
                "id": "ai_executor_task_sql",
                "input_payload": {},
                "instruction": "run tests",
                "logs": [],
                "plugin_invocation_log_id": None,
                "request_config": {},
                "result_json": {},
                "runner_id": "runner_sql",
                "scheduled_job_id": None,
                "scheduled_job_run_id": "scheduled_run_sql",
                "status": "queued",
                "timeout_seconds": 300,
                "updated_at": "2026-06-24T01:00:00+00:00",
                "workspace_root": "/workspace",
            },
        ]


def auth_headers(username: str = "admin@example.com", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_dingtalk_p0_marketplace_exposes_standard_mcp_capabilities():
    app.state.store.reset()
    headers = auth_headers()

    payload = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    by_code = {item["code"]: item for item in payload["items"]}

    expected = {
        "dingtalk_aitable": ("9555", "aitable", "钉钉 AI 表格"),
        "dingtalk_bot": ("9595", "bot", "钉钉机器人消息"),
        "dingtalk_contact": ("2400", "contact", "钉钉通讯录"),
        "dingtalk_doc": ("9629", "doc", "钉钉文档"),
        "dingtalk_drive": ("9638", "drive", "钉钉钉盘"),
        "dingtalk_wiki": ("9730", "wiki", "钉钉知识库"),
    }
    for code, (mcp_id, _server_name, name) in expected.items():
        item = by_code[code]
        assert item["name"] == name
        assert item["protocol"] == "mcp_streamable_http"
        assert item["publisher"] == "钉钉官方"
        assert item["connection_defaults"]["auth_type"] == "url_key"
        assert item["connection_defaults"]["endpoint_url"] == ""
        assert item["connection_defaults"]["request_config"] == (
            {"base_id": ""} if code == "dingtalk_aitable" else {}
        )
        assert item["connection_defaults"]["auth_config"]["query_key"] == "key"
        assert item["connection_defaults"]["auth_config"]["auth_subject_type"] == "user"
        assert item["connection_schema"]["sections"][0]["key"] == "dingtalk_mcp"
        if code == "dingtalk_aitable":
            aitable_fields = item["connection_schema"]["sections"][1]["fields"]
            assert aitable_fields[0]["key"] == "base_id"
            assert aitable_fields[0]["path"] == "request_config.base_id"
            assert aitable_fields[0]["required"] is True
        assert item["capability_discovery"]["known_tools"]
        assert item["capability_discovery"]["mcp_id"] == mcp_id


def test_dingtalk_p0_action_templates_include_risk_tiers_and_tool_metadata():
    app.state.store.reset()
    headers = auth_headers()

    payload = client.get("/api/system/plugin-action-templates", headers=headers).json()["data"]
    by_code = {item["code"]: item for item in payload["items"]}

    expected_templates = {
        "dingtalk_aitable_query_records": (
            "dingtalk_aitable",
            "aitable.search_records",
            "read",
            "钉钉 AI 表格 - 查询记录",
        ),
        "dingtalk_aitable_create_records": (
            "dingtalk_aitable",
            "create_records",
            "write",
            "钉钉 AI 表格 - 新增记录",
        ),
        "dingtalk_bot_send_message": (
            "dingtalk_bot",
            "bot.batch_send_robot_msg_to_users",
            "notify",
            "钉钉机器人 - 发送消息",
        ),
        "dingtalk_contact_search_user": (
            "dingtalk_contact",
            "contact.search_user_by_key_word",
            "read",
            "钉钉通讯录 - 搜索用户",
        ),
        "dingtalk_doc_create_document": (
            "dingtalk_doc",
            "create_document",
            "write",
            "钉钉文档 - 创建文档",
        ),
        "dingtalk_doc_get_content": (
            "dingtalk_doc",
            "get_document_content",
            "sensitive_read",
            "钉钉文档 - 读取内容",
        ),
        "dingtalk_doc_search": (
            "dingtalk_doc",
            "search_documents",
            "read",
            "钉钉文档 - 搜索文档",
        ),
        "dingtalk_doc_update_content": (
            "dingtalk_doc",
            "update_document",
            "write",
            "钉钉文档 - 更新内容",
        ),
        "dingtalk_drive_list_files": (
            "dingtalk_drive",
            "drive.list_files",
            "read",
            "钉钉钉盘 - 列出文件",
        ),
        "dingtalk_wiki_search_spaces": (
            "dingtalk_wiki",
            "wiki.search_wikiSpaces",
            "read",
            "钉钉知识库 - 搜索空间",
        ),
    }
    for code, (plugin_code, tool_name, risk_tier, default_name) in expected_templates.items():
        template = by_code[code]
        assert template["plugin_code"] == plugin_code
        assert template["action_type"] == "mcp_tool"
        assert template["risk_tier"] == risk_tier
        assert template["name"] == default_name
        assert template["default_name"] == default_name
        assert template["request_config"]["tool_name"] == tool_name
        assert template["request_config"]["mcp"]["provider"] == "dingtalk"
        expected_write_target = {
            "dingtalk_aitable_create_records": "dingtalk_aitable_records",
            "dingtalk_doc_update_content": "dingtalk_document",
        }.get(code, "scheduled_job_result")
        assert template["result_mapping"]["write_target"] == expected_write_target
    create_records_template = by_code["dingtalk_aitable_create_records"]
    assert create_records_template["form_defaults"] == {
        "records_template": "{{result_json}}",
        "table_id": "",
    }
    assert create_records_template["request_config"]["tool_schema"]["required"] == [
        "baseId",
        "tableId",
        "records",
    ]
    update_template = by_code["dingtalk_doc_update_content"]
    assert update_template["form_defaults"] == {
        "content": "{{result_summary}}",
        "document_id": "",
        "mode": "append",
    }
    assert update_template["request_config"]["tool_schema"]["properties"]["mode"]["enum"] == [
        "append",
        "overwrite",
    ]


def test_dingtalk_marketplace_exposes_auth_guide_discovery_governance_and_scenarios():
    app.state.store.reset()
    headers = auth_headers()

    payload = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    by_code = {item["code"]: item for item in payload["items"]}
    item = by_code["dingtalk_doc"]

    authorization_guide = item["authorization_guide"]
    assert [subject["type"] for subject in authorization_guide["subjects"]] == [
        "user",
        "system",
        "app",
    ]
    assert authorization_guide["url_key"]["query_key"] == "key"
    assert "StreamableHttp URL 获取方式" in authorization_guide["url_key"]["title"]
    assert authorization_guide["credential_reuse"]["supports_vault_ref"] is True
    assert authorization_guide["credential_reuse"]["example_refs"] == [
        "vault/dingtalk/shared/url_key",
        "env:DINGTALK_MCP_KEY",
    ]

    capability_discovery = item["capability_discovery"]
    assert capability_discovery["mode"] == "tools_list"
    assert capability_discovery["jsonrpc_method"] == "tools/list"
    assert capability_discovery["drift_policy"]["new_tool"] == "suggest_action_template"
    assert "get_document_content" in capability_discovery["known_tools"]
    assert "update_document" in capability_discovery["known_tools"]
    assert "钉钉文档 - 更新内容" in item["action_templates"]

    governance_policy = item["governance_policy"]
    assert governance_policy["product_scope_required"] is True
    assert {"admin", "rd_owner", "product_owner"}.issubset(
        set(governance_policy["allowed_roles"]),
    )
    assert "sensitive_read_audit" in governance_policy["high_risk_controls"]
    assert "write_before_execute_review" in governance_policy["high_risk_controls"]
    assert "notify_anti_mis_send" in governance_policy["high_risk_controls"]

    observability = item["observability"]
    assert observability["health_dashboard"]["enabled"] is True
    assert {
        "success_rate",
        "latency_p95_ms",
        "failure_reason_distribution",
        "key_expiry_alerts",
        "action_trend",
        "redacted_replay",
    }.issubset(set(observability["metrics"]))

    scenario_codes = {scenario["code"] for scenario in item["business_scenario_templates"]}
    assert {
        "dingtalk_knowledge_import",
        "dingtalk_inspection_bot_notice",
        "dingtalk_solution_doc_generation",
    }.issubset(scenario_codes)


def test_dingtalk_action_templates_apply_high_risk_governance():
    app.state.store.reset()
    headers = auth_headers()

    payload = client.get("/api/system/plugin-action-templates", headers=headers).json()["data"]
    by_code = {item["code"]: item for item in payload["items"]}

    sensitive_read = by_code["dingtalk_doc_get_content"]
    assert sensitive_read["requires_human_review"] is True
    assert sensitive_read["governance"]["product_scope_required"] is True
    assert "dingtalk.sensitive_read" in sensitive_read["governance"]["audit_events"]
    assert "sensitive_read_audit" in sensitive_read["governance"]["controls"]

    document_write = by_code["dingtalk_doc_create_document"]
    assert document_write["requires_human_review"] is True
    assert "write_before_execute_review" in document_write["governance"]["controls"]
    assert "dingtalk.write" in document_write["governance"]["audit_events"]

    document_update = by_code["dingtalk_doc_update_content"]
    assert document_update["requires_human_review"] is True
    assert "write_before_execute_review" in document_update["governance"]["controls"]
    assert "dingtalk.write" in document_update["governance"]["audit_events"]

    notification = by_code["dingtalk_bot_send_message"]
    assert notification["requires_human_review"] is True
    assert "notify_anti_mis_send" in notification["governance"]["controls"]
    assert notification["governance"]["anti_mis_send"]["enabled"] is True
    assert notification["governance"]["anti_mis_send"]["recipient_allowlist_required"] is True
    assert {"admin", "rd_owner", "product_owner"}.issubset(
        set(notification["governance"]["allowed_roles"]),
    )


def test_dingtalk_connection_tool_discovery_detects_tool_drift_and_redacts_url_key(
    monkeypatch,
):
    app.state.store.reset()
    headers = auth_headers()
    captured_requests: list[dict[str, object]] = []

    marketplace = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    dingtalk_doc = {item["code"]: item for item in marketplace["items"]}["dingtalk_doc"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            **dingtalk_doc["connection_defaults"],
            "auth_config": {
                "query_key": "key",
            },
            "endpoint_url": (
                "https://mcp-gw.dingtalk.com/server/doc-instance-123?key=dingtalk-url-key-secret"
            ),
            "name": "钉钉文档个人授权",
            "plugin_id": dingtalk_doc["plugin_id"],
            "request_config": {
                "query": {
                    "auth_subject_type": "user",
                    "mcp_id": "9629",
                    "provider": "dingtalk",
                    "server_name": "doc",
                },
            },
        },
        headers=headers,
    ).json()["data"]
    assert connection["endpoint_url"] == "https://mcp-gw.dingtalk.com/server/doc-instance-123"
    assert connection["auth_config"]["secret_ref"] == "dingtalk-url-key-secret"
    assert connection["auth_config"]["auth_subject_type"] == "user"
    assert connection["request_config"] == {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, *_args):
            return json.dumps(
                {
                    "id": "discovery",
                    "jsonrpc": "2.0",
                    "result": {
                        "tools": [
                            {
                                "description": "搜索文档",
                                "inputSchema": {
                                    "properties": {
                                        "keyword": {"type": "string"},
                                        "max_rows": {"type": "integer"},
                                    },
                                    "type": "object",
                                },
                                "name": "search_documents",
                            },
                            {
                                "description": "创建文档",
                                "inputSchema": {
                                    "properties": {
                                        "markdown": {"type": "string"},
                                        "name": {"type": "string"},
                                    },
                                    "type": "object",
                                },
                                "name": "create_document",
                            },
                            {
                                "description": "导出文档",
                                "inputSchema": {
                                    "properties": {"nodeId": {"type": "string"}},
                                    "type": "object",
                                },
                                "name": "export_document",
                            },
                        ],
                    },
                },
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_requests.append(
            {
                "body": json.loads(request.data.decode("utf-8")),
                "timeout": timeout,
                "url": request.full_url,
            },
        )
        return FakeResponse()

    monkeypatch.setattr(plugin_dingtalk_operations, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/discover-tools",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert captured_requests[0]["body"]["method"] == "tools/list"
    parsed_url = urlparse(str(captured_requests[0]["url"]))
    assert f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}" == (
        "https://mcp-gw.dingtalk.com/server/doc-instance-123"
    )
    assert parse_qs(parsed_url.query)["key"] == ["dingtalk-url-key-secret"]
    assert data["request_summary"]["query"]["key"] == "***"
    assert data["status"] == "drift_detected"
    assert data["tool_count"] == 3
    assert data["new_tools"] == ["export_document"]
    assert data["missing_tools"] == [
        "get_document_content",
        "update_document",
    ]
    assert data["schema_changed_tools"] == ["search_documents"]
    assert data["suggestions"][0]["type"] == "suggest_action_template"
    assert "dingtalk-url-key-secret" not in str(data)


def test_dingtalk_plugin_observability_summarizes_health_and_redacted_replay():
    app.state.store.reset()
    headers = auth_headers()

    marketplace = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    dingtalk_doc = {item["code"]: item for item in marketplace["items"]}["dingtalk_doc"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            **dingtalk_doc["connection_defaults"],
            "auth_config": {
                "key_expires_at": "2026-07-12T00:00:00+00:00",
                "query_key": "key",
                "secret_ref": "dingtalk-url-key-secret",
            },
            "endpoint_url": "https://mcp-gw.dingtalk.com/server/doc-instance-123",
            "name": "钉钉文档个人授权",
            "plugin_id": dingtalk_doc["plugin_id"],
        },
        headers=headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "read_dingtalk_doc",
            "connection_id": connection["id"],
            "name": "读取钉钉文档",
            "plugin_id": dingtalk_doc["plugin_id"],
            "request_config": {"tool_name": "get_document_content"},
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=headers,
    ).json()["data"]
    now = datetime.now(UTC).isoformat()
    for log in [
        {
            "action_id": action["id"],
            "connection_id": connection["id"],
            "created_at": now,
            "created_by": "user_admin",
            "error_code": None,
            "error_message": None,
            "id": "plugin_invocation_dingtalk_success",
            "latency_ms": 120,
            "plugin_id": dingtalk_doc["plugin_id"],
            "request_summary": {
                "request_preview": {
                    "query": {"key": "***", "provider": "dingtalk"},
                    "tool_name": "get_document_content",
                },
            },
            "response_summary": {"json": {"ok": True}},
            "scheduled_job_id": None,
            "scheduled_job_run_id": None,
            "status": "succeeded",
            "trace_id": "trace-success",
            "trigger_type": "manual",
            "updated_at": now,
        },
        {
            "action_id": action["id"],
            "connection_id": connection["id"],
            "created_at": now,
            "created_by": "user_admin",
            "error_code": "HTTPError",
            "error_message": "403 Forbidden",
            "id": "plugin_invocation_dingtalk_failed",
            "latency_ms": 360,
            "plugin_id": dingtalk_doc["plugin_id"],
            "request_summary": {
                "request_preview": {
                    "query": {"key": "***", "provider": "dingtalk"},
                    "tool_name": "get_document_content",
                },
            },
            "response_summary": {"status_code": 403},
            "scheduled_job_id": None,
            "scheduled_job_run_id": None,
            "status": "failed",
            "trace_id": "trace-failed",
            "trigger_type": "manual",
            "updated_at": now,
        },
    ]:
        app.state.store.plugin_invocation_logs[log["id"]] = log

    response = client.get("/api/system/plugin-observability?provider=dingtalk", headers=headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["provider"] == "dingtalk"
    assert data["summary"]["total_invocations"] == 2
    assert data["summary"]["success_rate"] == 0.5
    assert data["summary"]["latency_p95_ms"] >= 120
    assert data["failure_reason_distribution"] == [{"reason": "HTTPError", "count": 1}]
    assert data["action_trend"][0]["action_code"] == "read_dingtalk_doc"
    assert data["key_expiry_alerts"][0]["connection_id"] == connection["id"]
    assert data["redacted_recent_replays"][0]["request_preview"]["query"]["key"] == "***"
    assert "dingtalk-url-key-secret" not in str(data)


def test_mcp_streamable_http_url_key_invocation_uses_query_key_and_redacts_log(
    monkeypatch,
):
    app.state.store.reset()
    headers = auth_headers()
    captured_requests: list[dict[str, object]] = []

    plugin_response = client.post(
        "/api/system/plugins",
        json={
            "category": "collaboration",
            "code": "dingtalk_custom_doc",
            "description": "测试钉钉文档 Streamable HTTP MCP",
            "name": "测试钉钉文档",
            "protocol": "mcp_streamable_http",
            "risk_level": "high",
            "status": "active",
        },
        headers=headers,
    )
    assert plugin_response.status_code == 200, plugin_response.text
    plugin = plugin_response.json()["data"]
    connection_response = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"query_key": "key", "secret_ref": "dingtalk-url-key-secret"},
            "auth_type": "url_key",
            "endpoint_url": "https://mcp-gw.dingtalk.com/server/doc-instance-123",
            "environment": "prod",
            "name": "钉钉文档个人授权",
            "plugin_id": plugin["id"],
            "request_config": {
                "query": {
                    "auth_subject_type": "user",
                    "mcp_id": "9629",
                    "provider": "dingtalk",
                    "server_name": "doc",
                },
            },
            "status": "active",
        },
        headers=headers,
    )
    assert connection_response.status_code == 200, connection_response.text
    connection = connection_response.json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "search_dingtalk_doc",
            "connection_id": connection["id"],
            "name": "搜索钉钉文档",
            "plugin_id": plugin["id"],
            "request_config": {
                "arguments": {
                    "max_rows": 20,
                },
                "tool_name": "search_documents",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=headers,
    ).json()["data"]

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(
                {
                    "id": action["id"],
                    "jsonrpc": "2.0",
                    "result": {"content": [{"text": "found"}]},
                },
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_requests.append(
            {
                "body": json.loads(request.data.decode("utf-8")),
                "headers": dict(request.header_items()),
                "timeout": timeout,
                "url": request.full_url,
            },
        )
        return FakeResponse()

    monkeypatch.setattr(plugin_invocation_runtime, "urlopen", fake_urlopen)

    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"keyword": "AI Brain"}},
        headers=headers,
    )

    assert invoked.status_code == 200, invoked.text
    parsed_url = urlparse(str(captured_requests[0]["url"]))
    assert f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}" == (
        "https://mcp-gw.dingtalk.com/server/doc-instance-123"
    )
    assert parse_qs(parsed_url.query) == {"key": ["dingtalk-url-key-secret"]}
    request_body = captured_requests[0]["body"]
    assert request_body["method"] == "tools/call"
    assert request_body["params"] == {
        "arguments": {
            "keyword": "AI Brain",
            "max_rows": 20,
        },
        "name": "search_documents",
    }
    assert captured_requests[0]["headers"]["Accept"] == "application/json, text/event-stream"
    data = invoked.json()["data"]
    request_preview = data["request_summary"]["request_preview"]
    assert request_preview["protocol"] == "mcp_streamable_http"
    assert request_preview["arguments"] == {
        "keyword": "AI Brain",
        "max_rows": 20,
    }
    assert request_preview["query"]["key"] == "***"
    assert "dingtalk-url-key-secret" not in str(data)


def test_dingtalk_document_trial_infers_update_tool_for_legacy_actions(monkeypatch):
    app.state.store.reset()
    headers = auth_headers()
    captured_requests: list[dict[str, object]] = []

    marketplace = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    dingtalk_doc = {item["code"]: item for item in marketplace["items"]}["dingtalk_doc"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            **dingtalk_doc["connection_defaults"],
            "auth_config": {"query_key": "key", "secret_ref": "dingtalk-url-key-secret"},
            "endpoint_url": "https://mcp-gw.dingtalk.com/server/doc-instance-123",
            "name": "钉钉文档个人授权",
            "plugin_id": dingtalk_doc["plugin_id"],
        },
        headers=headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "legacy_update_dingtalk_document",
            "connection_id": connection["id"],
            "name": "历史钉钉文档更新动作",
            "plugin_id": dingtalk_doc["plugin_id"],
            "request_config": {},
            "result_mapping": {
                "content_template": "{{result_summary}}",
                "document_id": (
                    "https://alidocs.dingtalk.com/i/nodes/"
                    "b9Y4gmKWrekkKx2ET4dzY39d8GXn6lpz?doc_type=wiki_doc"
                ),
                "document_id_path": "$.document_id",
                "status_path": "$.status",
                "write_mode": "append",
                "write_target": "dingtalk_document",
            },
            "status": "active",
        },
        headers=headers,
    ).json()["data"]
    assert action["request_config"] == {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(
                {
                    "id": action["id"],
                    "jsonrpc": "2.0",
                    "result": {
                        "document_id": "b9Y4gmKWrekkKx2ET4dzY39d8GXn6lpz",
                        "status": "updated",
                    },
                },
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_requests.append(
            {
                "body": json.loads(request.data.decode("utf-8")),
                "timeout": timeout,
                "url": request.full_url,
            },
        )
        return FakeResponse()

    monkeypatch.setattr(plugin_invocation_runtime, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        json={"connection_id": connection["id"], "input_payload": {}},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["request_preview"]["tool_name"] == "update_document"
    assert data["request_preview"]["arguments"] == {
        "format": "markdown",
        "markdown": "{{result_summary}}",
        "mode": "append",
        "nodeId": "b9Y4gmKWrekkKx2ET4dzY39d8GXn6lpz",
    }
    assert captured_requests[0]["body"]["params"] == {
        "arguments": {
            "format": "markdown",
            "markdown": "{{result_summary}}",
            "mode": "append",
            "nodeId": "b9Y4gmKWrekkKx2ET4dzY39d8GXn6lpz",
        },
        "name": "update_document",
    }


def test_dingtalk_aitable_create_records_trial_uses_configured_target(monkeypatch):
    app.state.store.reset()
    headers = auth_headers()
    captured_requests: list[dict[str, object]] = []

    marketplace = client.get("/api/system/plugin-marketplace", headers=headers).json()["data"]
    dingtalk_aitable = {item["code"]: item for item in marketplace["items"]}["dingtalk_aitable"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            **dingtalk_aitable["connection_defaults"],
            "auth_config": {"query_key": "key", "secret_ref": "dingtalk-url-key-secret"},
            "endpoint_url": "https://mcp-gw.dingtalk.com/server/aitable-instance-123",
            "name": "钉钉表格个人授权",
            "plugin_id": dingtalk_aitable["plugin_id"],
            "request_config": {
                "base_id": "https://alidocs.dingtalk.com/i/nodes/ndMj49yWjY44OlDEsRBpgNK483pmz5aA?utm_scene=team_space"
            },
        },
        headers=headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "create_dingtalk_aitable_records",
            "connection_id": connection["id"],
            "name": "钉钉 AI 表格 - 新增记录",
            "plugin_id": dingtalk_aitable["plugin_id"],
            "request_config": {},
            "result_mapping": {
                "records_template": '[{"cells":{"field_title":"测试记录"}}]',
                "record_id_path": "$.result.recordIds",
                "status_path": "$.success",
                "table_id": "tbl-001",
                "write_target": "dingtalk_aitable_records",
            },
            "status": "active",
        },
        headers=headers,
    ).json()["data"]
    assert action["request_config"] == {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(
                {
                    "id": action["id"],
                    "jsonrpc": "2.0",
                    "result": {"recordIds": ["rec-001"]},
                    "success": True,
                },
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_requests.append(
            {
                "body": json.loads(request.data.decode("utf-8")),
                "timeout": timeout,
                "url": request.full_url,
            },
        )
        return FakeResponse()

    monkeypatch.setattr(plugin_invocation_runtime, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        json={"connection_id": connection["id"], "input_payload": {}},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "succeeded"
    assert data["request_preview"]["tool_name"] == "create_records"
    assert data["request_preview"]["arguments"] == {
        "baseId": "ndMj49yWjY44OlDEsRBpgNK483pmz5aA",
        "records": [{"cells": {"field_title": "测试记录"}}],
        "tableId": "tbl-001",
    }
    assert captured_requests[0]["body"]["params"] == {
        "arguments": {
            "baseId": "ndMj49yWjY44OlDEsRBpgNK483pmz5aA",
            "records": [{"cells": {"field_title": "测试记录"}}],
            "tableId": "tbl-001",
        },
        "name": "create_records",
    }
    assert data["write_preview"]["write_target"] == "dingtalk_aitable_records"
    assert data["write_preview"]["record_ids"] == ["rec-001"]


def create_plugin_bundle(headers: dict[str, str]) -> tuple[dict, dict, dict]:
    plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "devops",
            "code": "gitlab_metrics",
            "description": "采集 GitLab 指标",
            "name": "GitLab 指标插件",
            "protocol": "http",
            "risk_level": "medium",
            "status": "active",
        },
        headers=headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"header_name": "PRIVATE-TOKEN", "secret_ref": "vault/gitlab/token"},
            "auth_type": "api_key_header",
            "endpoint_url": "https://gitlab.example.com",
            "environment": "test",
            "max_retries": 1,
            "name": "测试 GitLab",
            "plugin_id": plugin["id"],
            "request_config": {
                "headers": {
                    "Authorization": "APPCODE connection-secret",
                    "X-Connection-Source": "connection-default",
                    "X-Override": "connection",
                },
                "query": {"scope": "connection", "shared_token": "gitlab"},
            },
            "status": "active",
            "timeout_seconds": 30,
        },
        headers=headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "fetch_daily_metrics",
            "connection_id": connection["id"],
            "input_schema": {"type": "object"},
            "name": "拉取每日指标",
            "output_schema": {"type": "object"},
            "plugin_id": plugin["id"],
            "request_config": {
                "method": "GET",
                "mock_response_json": {"commits": 8, "mrs": 2},
                "path": "/api/v4/projects/1/metrics",
                "headers": {"X-Action-Source": "action-default", "X-Override": "action"},
                "query": {"metric": "daily", "scope": "action"},
            },
            "result_mapping": {"records_imported_path": "$.commits"},
            "status": "active",
        },
        headers=headers,
    ).json()["data"]
    return plugin, connection, action


def test_plugin_action_create_can_derive_plugin_from_connection():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, _action = create_plugin_bundle(admin_headers)
    other_plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "devops",
            "code": "other_metrics",
            "description": "备用指标插件",
            "name": "备用指标插件",
            "protocol": "http",
            "risk_level": "medium",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    created = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "fetch_daily_metrics_without_plugin",
            "connection_id": connection["id"],
            "name": "按连接拉取每日指标",
            "request_config": {"method": "GET", "path": "/metrics"},
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    )

    assert created.status_code == 200
    created_action = created.json()["data"]
    assert created_action["connection_id"] == connection["id"]
    assert created_action["plugin_id"] == plugin["id"]

    mismatched = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "fetch_daily_metrics_mismatch",
            "connection_id": connection["id"],
            "name": "插件连接不匹配",
            "plugin_id": other_plugin["id"],
            "request_config": {"method": "GET", "path": "/metrics"},
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    )

    assert mismatched.status_code == 400
    assert mismatched.json()["detail"]["code"] == "PLUGIN_CONNECTION_MISMATCH"


def test_plugin_action_patch_can_clear_connection_reference():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, _connection, action = create_plugin_bundle(admin_headers)

    response = client.patch(
        f"/api/system/plugin-actions/{action['id']}",
        json={"connection_id": None},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["connection_id"] is None
    assert data["plugin_id"] == plugin["id"]
    assert app.state.store.plugin_actions[action["id"]]["connection_id"] is None


def create_product(headers: dict[str, str]) -> dict:
    return client.post(
        "/api/products",
        json={"code": "maxcompute-insight-product", "name": "MaxCompute 洞察产品"},
        headers=headers,
    ).json()["data"]


def test_plugins_connections_and_actions_are_admin_managed_plaintext_and_audited():
    app.state.store.reset()
    admin_headers = auth_headers()
    reviewer_headers = auth_headers("reviewer@example.com", "reviewer123")

    forbidden = client.post(
        "/api/system/plugins",
        json={"code": "forbidden", "name": "无权插件", "protocol": "http"},
        headers=reviewer_headers,
    )
    assert forbidden.status_code == 403

    plugin, connection, action = create_plugin_bundle(admin_headers)

    assert plugin["id"].startswith("plugin_")
    assert plugin["protocol"] == "http"
    assert connection["auth_config"]["secret_ref"] == "vault/gitlab/token"
    assert connection["request_config"]["headers"]["Authorization"] == "APPCODE connection-secret"
    assert connection["request_config"]["headers"]["X-Connection-Source"] == "connection-default"
    assert action["connection_id"] == connection["id"]

    listed_connections = client.get(
        f"/api/system/plugin-connections?plugin_id={plugin['id']}",
        headers=admin_headers,
    ).json()["data"]
    assert listed_connections["total"] == 1
    assert listed_connections["items"][0]["auth_config"]["secret_ref"] == "vault/gitlab/token"
    assert (
        listed_connections["items"][0]["request_config"]["headers"]["Authorization"]
        == "APPCODE connection-secret"
    )
    assert listed_connections["items"][0]["request_config"]["query"]["shared_token"] == "gitlab"

    audit_events = client.get("/api/audit/events", headers=admin_headers).json()["data"]["items"]
    event_types = [event["event_type"] for event in audit_events]
    assert "plugin.created" in event_types
    assert "plugin_connection.created" in event_types
    assert "plugin_action.created" in event_types
    assert "vault/gitlab/token" not in str(audit_events)


def test_plugin_marketplace_lists_official_catalog_with_runtime_status():
    app.state.store.reset()
    admin_headers = auth_headers()

    marketplace = client.get(
        "/api/system/plugin-marketplace",
        headers=admin_headers,
    )

    assert marketplace.status_code == 200
    items = marketplace.json()["data"]["items"]
    by_code = {item["code"]: item for item in items}
    assert set(by_code) == {
        "ai_executor",
        "dingtalk_aitable",
        "dingtalk_bot",
        "dingtalk_contact",
        "dingtalk_doc",
        "dingtalk_drive",
        "dingtalk_wiki",
        "email",
        "github",
        "gitlab",
        "internal_data_source",
        "jenkins",
        "observability",
    }
    assert by_code["ai_executor"]["installed"] is True
    assert by_code["ai_executor"]["is_system"] is True
    assert by_code["ai_executor"]["latest_template_version"] == "v1"
    assert by_code["ai_executor"]["template_version"] == "v1"
    assert by_code["ai_executor"]["upgrade_available"] is False
    assert by_code["ai_executor"]["version_status"] == "latest"
    assert by_code["ai_executor"]["plugin_id"] == "plugin_standard_ai_executor"
    assert "AI 执行器下达指令" in by_code["ai_executor"]["action_templates"]
    assert "执行完成后同步回写" in by_code["ai_executor"]["recommended_scenarios"]
    assert by_code["ai_executor"]["connection_defaults"]["protocol"] == "runner_polling"
    assert (
        by_code["ai_executor"]["connection_defaults"]["endpoint_url"] == "model-gateway://default"
    )
    assert by_code["ai_executor"]["connection_defaults"]["auth_type"] == "none"
    assert by_code["ai_executor"]["connection_defaults"]["auth_config"] == {}
    ai_executor_query = by_code["ai_executor"]["connection_defaults"]["request_config"]["query"]
    assert ai_executor_query["executor_type"] == "model_gateway"
    assert ai_executor_query["runner_id"] == "ai_executor_runner_system_default"
    assert ai_executor_query["supported_executor_types"] == [
        "model_gateway",
        "codex",
        "claude",
        "hermes",
        "openclaw",
    ]
    assert ai_executor_query["result_callback_url"] == ""
    assert ai_executor_query["workspace_root"] == "/workspace"
    ai_executor_schema = by_code["ai_executor"]["connection_schema"]
    assert ai_executor_schema["sections"][0]["title"] == "执行器调用配置"
    assert ai_executor_schema["sections"][0]["fields"][0]["key"] == "runner_id"
    assert ai_executor_schema["sections"][0]["fields"][1]["options"] == [
        "model_gateway",
        "codex",
        "claude",
        "hermes",
        "openclaw",
    ]
    assert "aliyun_maxcompute" not in by_code
    assert by_code["github"]["installed"] is True
    assert by_code["github"]["is_system"] is True
    assert by_code["github"]["plugin_id"] == "plugin_standard_github"
    assert by_code["github"]["publisher"] == "AI Brain 官方"
    assert "GitHub 代码巡检" in by_code["github"]["action_templates"]
    assert by_code["github"]["connection_template_version"] == "v1"
    assert by_code["github"]["latest_template_version"] == "v1"
    assert by_code["github"]["template_version"] == "v1"
    assert by_code["github"]["version_status"] == "latest"
    assert by_code["github"]["connection_defaults"]["auth_type"] == "bearer"
    assert by_code["github"]["connection_defaults"]["auth_config"] == {
        "token_ref": "env:GITHUB_TOKEN",
        "webhook_secret_ref": "env:GITHUB_WEBHOOK_SECRET",
    }
    assert by_code["github"]["connection_defaults"]["endpoint_url"] == "https://api.github.com"
    github_request_config = by_code["github"]["connection_defaults"]["request_config"]
    assert github_request_config["query"] == {}
    assert github_request_config["event_types"] == [
        "pull_request",
        "push",
        "workflow_run",
    ]
    assert github_request_config["write_permissions"] == ["comment", "review", "merge"]
    assert github_request_config["webhook_path"] == (
        "/api/integrations/webhooks/github/{connection_id}"
    )
    github_repository_field = by_code["github"]["connection_schema"]["sections"][0]["fields"][0]
    assert github_repository_field["key"] == "repository_url"
    assert github_repository_field["label"] == "仓库地址"
    assert github_repository_field["required"] is False
    assert github_repository_field["managed_query_keys"] == ["owner", "repo"]
    assert (
        by_code["github"]["connection_defaults"]["request_config"]["headers"][
            "X-GitHub-Api-Version"
        ]
        == "2022-11-28"
    )
    assert by_code["gitlab"]["connection_defaults"]["auth_config"] == {
        "header_name": "PRIVATE-TOKEN",
        "secret_ref": "env:GITLAB_TOKEN",
        "webhook_secret_ref": "env:GITLAB_WEBHOOK_SECRET",
    }
    assert by_code["gitlab"]["connection_defaults"]["endpoint_url"] == "http://gitlab.local"
    gitlab_request_config = by_code["gitlab"]["connection_defaults"]["request_config"]
    assert gitlab_request_config["query"] == {}
    assert gitlab_request_config["event_types"] == [
        "Job Hook",
        "Merge Request Hook",
        "Pipeline Hook",
        "Push Hook",
    ]
    assert gitlab_request_config["write_permissions"] == ["comment", "review", "merge"]
    assert gitlab_request_config["webhook_path"] == (
        "/api/integrations/webhooks/gitlab/{connection_id}"
    )
    assert by_code["jenkins"]["installed"] is True
    assert by_code["jenkins"]["plugin_id"] == "plugin_standard_jenkins"
    assert by_code["jenkins"]["connection_defaults"]["auth_type"] == "basic"
    assert by_code["jenkins"]["connection_defaults"]["auth_config"] == {
        "password_ref": "env:JENKINS_API_TOKEN",
        "username": "jenkins-bot",
        "webhook_secret_ref": "env:JENKINS_WEBHOOK_SECRET",
    }
    assert by_code["jenkins"]["connection_defaults"]["request_config"]["webhook_path"] == (
        "/api/integrations/webhooks/jenkins/{connection_id}"
    )
    jenkins_fields = by_code["jenkins"]["connection_schema"]["sections"][0]["fields"]
    assert [field["key"] for field in jenkins_fields] == [
        "username",
        "password_ref",
        "webhook_secret_ref",
    ]
    gitlab_project_field = by_code["gitlab"]["connection_schema"]["sections"][0]["fields"][0]
    assert gitlab_project_field["key"] == "gitlab_project_url"
    assert gitlab_project_field["label"] == "GitLab 地址"
    assert gitlab_project_field["required"] is False
    assert gitlab_project_field["managed_query_keys"] == [
        "api_version",
        "group_id",
        "project_id",
        "project_path",
    ]
    email_defaults = by_code["email"]["connection_defaults"]
    assert email_defaults["request_config"]["headers"] == {
        "Content-Type": "application/json",
    }
    email_query = email_defaults["request_config"]["query"]
    assert email_query["send_protocol"] == "smtp"
    assert email_query["receive_protocol"] == "imap"
    assert email_query["smtp_host"] == "smtp.example.com"
    assert email_query["smtp_port"] == 465
    assert email_query["imap_host"] == "imap.example.com"
    assert email_query["imap_port"] == 993
    assert email_query["mailbox_folder"] == "INBOX"
    assert email_query["poll_since"] == "{{current_date-7}}"
    assert by_code["email"]["connection_schema"]["sections"][1]["title"] == "收件配置"
    observability_defaults = by_code["observability"]["connection_defaults"]
    assert by_code["observability"]["plugin_id"] == "plugin_standard_observability"
    assert by_code["observability"]["publisher"] == "AI Brain 官方"
    assert "线上日志指标查询" in by_code["observability"]["action_templates"]
    assert observability_defaults["auth_type"] == "api_key_header"
    assert observability_defaults["endpoint_url"] == "https://logs.example.com/api"
    assert observability_defaults["auth_config"]["webhook_secret_ref"] == (
        "env:OBSERVABILITY_WEBHOOK_SECRET"
    )
    assert observability_defaults["request_config"]["event_provider"] == "prometheus"
    assert observability_defaults["request_config"]["webhook_path"] == (
        "/api/integrations/webhooks/{event_provider}/{connection_id}"
    )
    assert observability_defaults["request_config"]["query"]["window_minutes"] == 30
    observability_provider_field = by_code["observability"]["connection_schema"]["sections"][0][
        "fields"
    ][0]
    assert observability_provider_field["key"] == "event_provider"
    assert [option["value"] for option in observability_provider_field["options"]] == [
        "prometheus",
        "opentelemetry",
        "sentry",
    ]
    assert by_code["github"]["connection_count"] == 0
    assert by_code["github"]["action_count"] == 0
    internal_item = by_code["internal_data_source"]
    assert internal_item["plugin_id"] == "plugin_standard_internal_data_source"
    assert internal_item["protocol"] == "internal_read_model"
    assert internal_item["connection_defaults"]["endpoint_url"] == (
        "internal://e-ai-brain/business-data"
    )
    assert internal_item["connection_defaults"]["request_config"]["query"]["source_types"] == list(
        INTERNAL_DATA_SOURCE_DEFAULT_TYPES
    )
    internal_source_field = internal_item["connection_schema"]["sections"][0]["fields"][0]
    assert internal_source_field["key"] == "source_types"
    assert internal_source_field["type"] == "multi_select"
    assert internal_source_field["options"] == internal_data_source_source_options()
    internal_filter_fields = {
        field["key"]: field for field in internal_item["connection_schema"]["sections"][1]["fields"]
    }
    assert internal_filter_fields["product_id"]["label"] == "产品"
    assert internal_filter_fields["product_id"]["path"] == "request_config.query.product_id"
    assert internal_item["connection_schema"]["sections"][2]["title"] == "按源过滤"
    internal_source_filter_fields = {
        field["key"]: field for field in internal_item["connection_schema"]["sections"][2]["fields"]
    }
    assert (
        internal_source_filter_fields["requirements_status"]["path"]
        == "request_config.query.source_filters.requirements.status"
    )
    assert internal_source_filter_fields["requirements_status"]["visible_when_source_types"] == [
        "requirements",
    ]
    assert internal_source_filter_fields["requirements_priority"]["options"] == [
        {"label": "P0", "value": "P0"},
        {"label": "P1", "value": "P1"},
        {"label": "P2", "value": "P2"},
    ]
    assert internal_source_filter_fields["requirements_priority"]["visible_when_source_types"] == [
        "requirements",
    ]
    assert (
        internal_source_filter_fields["bugs_status"]["path"]
        == "request_config.query.source_filters.bugs.status"
    )
    assert internal_source_filter_fields["bugs_status"]["visible_when_source_types"] == ["bugs"]
    assert (
        internal_source_filter_fields["bugs_severity"]["path"]
        == "request_config.query.source_filters.bugs.severity"
    )
    assert internal_source_filter_fields["bugs_severity"]["visible_when_source_types"] == ["bugs"]
    assert "读取内部业务数据" in internal_item["action_templates"]

    missing_github_token = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {},
            "auth_type": "bearer",
            "endpoint_url": "https://api.github.com",
            "environment": "prod",
            "name": "缺少 Token 的 GitHub 连接",
            "plugin_id": "plugin_standard_github",
            "status": "active",
        },
        headers=admin_headers,
    )
    assert missing_github_token.status_code == 400
    assert missing_github_token.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert missing_github_token.json()["detail"]["message"] == "GitHub token_ref is required"

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"token_ref": "vault/github/token"},
            "auth_type": "bearer",
            "endpoint_url": "https://api.github.com",
            "environment": "prod",
            "name": "生产 GitHub 组织",
            "plugin_id": "plugin_standard_github",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    assert connection["auth_config"] == {"token_ref": "vault/github/token"}
    github_token_only_query = (connection.get("request_config") or {}).get("query") or {}
    assert "owner" not in github_token_only_query
    assert "repo" not in github_token_only_query
    client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "scan_github_code_inspection",
            "connection_id": connection["id"],
            "name": "GitHub 代码巡检",
            "plugin_id": "plugin_standard_github",
            "request_config": {
                "method": "GET",
                "path": "/repos/{{owner}}/{{repo}}/code-scanning/alerts",
            },
            "result_mapping": {
                "findings_path": "$.alerts",
                "write_target": "code_inspection_reports",
            },
            "status": "active",
        },
        headers=admin_headers,
    )

    marketplace = client.get(
        "/api/system/plugin-marketplace",
        headers=admin_headers,
    ).json()["data"]
    github_item = {item["code"]: item for item in marketplace["items"]}["github"]
    assert github_item["connection_count"] == 1
    assert github_item["action_count"] == 1


def test_plugin_action_templates_are_structured_for_dynamic_forms():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.get(
        "/api/system/plugin-action-templates",
        headers=admin_headers,
    )

    assert response.status_code == 200
    items = response.json()["data"]["items"]
    by_code = {item["code"]: item for item in items}
    assert set(by_code) >= {
        "ai_executor_command",
        "ai_executor_result_sync",
        "email_notification",
        "email_receive",
        "github_code_inspection",
        "internal_business_data_query",
        "gitlab_code_inspection",
        "observability_online_log_metrics",
    }
    assert "maxcompute_weekly_feedback" not in by_code
    internal_template = by_code["internal_business_data_query"]
    assert internal_template["plugin_code"] == "internal_data_source"
    assert internal_template["action_type"] == "internal_query"
    assert internal_template["request_config"] == {
        "tool_name": "internal_data_source.query",
    }
    ai_command_template = by_code["ai_executor_command"]
    assert ai_command_template["template_version"] == "v1"
    assert ai_command_template["plugin_code"] == "ai_executor"
    assert ai_command_template["action_type"] == "mcp_tool"
    assert "OpenClaw" in ai_command_template["description"]
    assert ai_command_template["form_defaults"]["executor_type"] == "model_gateway"
    assert ai_command_template["form_defaults"]["runner_id"] == "ai_executor_runner_system_default"
    assert ai_command_template["form_defaults"]["instruction_timeout_seconds"] == 1800
    assert ai_command_template["request_config"]["tool_name"] == "ai_executor.run_instruction"
    assert ai_command_template["request_config"]["executor_type"] == "{{executor_type}}"
    assert ai_command_template["request_config"]["runner_id"] == "{{runner_id}}"
    assert ai_command_template["request_config"]["instruction_timeout_seconds"] == (
        "{{instruction_timeout_seconds}}"
    )
    observability_template = by_code["observability_online_log_metrics"]
    assert observability_template["plugin_code"] == "observability"
    assert observability_template["default_code"] == "query_online_log_metrics"
    assert observability_template["request_config"]["path"] == "/logs/anomaly-metrics"
    assert observability_template["result_mapping"]["write_target"] == "scheduled_job_result"
    assert ai_command_template["request_config"]["query"]["runner_id"] == "{{runner_id}}"
    assert ai_command_template["request_config"]["wait_for_completion"] is True
    assert ai_command_template["result_mapping"]["write_target"] == "scheduled_job_result"
    ai_sync_template = by_code["ai_executor_result_sync"]
    assert ai_sync_template["plugin_code"] == "ai_executor"
    assert ai_sync_template["request_config"]["tool_name"] == "ai_executor.sync_result"
    assert ai_sync_template["request_config"]["query"]["result_callback_url"] == (
        "{{result_callback_url}}"
    )
    github_template = by_code["github_code_inspection"]
    assert github_template["template_version"] == "v1"
    assert github_template["plugin_code"] == "github"
    assert github_template["action_type"] == "http_request"
    assert github_template["request_config"]["path"] == (
        "/repos/{{owner}}/{{repo}}/code-scanning/alerts"
    )
    assert github_template["request_config"]["query"]["state"] == "open"
    assert github_template["result_mapping"]["write_target"] == "code_inspection_reports"
    email_template = by_code["email_notification"]
    assert email_template["template_version"] == "v1"
    assert email_template["request_config"]["path"] == "/messages/send"
    assert email_template["request_config"]["headers"]["Content-Type"] == "application/json"
    assert email_template["result_mapping"]["write_target"] == "email_notifications"
    email_receive_template = by_code["email_receive"]
    assert email_receive_template["plugin_code"] == "email"
    assert email_receive_template["request_config"]["path"] == "/messages/search"
    assert email_receive_template["request_config"]["query"]["folder"] == "{{mailbox_folder}}"
    assert email_receive_template["request_config"]["query"]["since"] == "{{poll_since}}"


def test_standard_internal_data_source_resources_are_available_for_scheduled_jobs():
    app.state.store.reset()
    admin_headers = auth_headers()

    connections_response = client.get("/api/system/plugin-connections", headers=admin_headers)
    assert connections_response.status_code == 200, connections_response.text
    connections = connections_response.json()["data"]["items"]
    connection = next(
        item
        for item in connections
        if item["id"] == "plugin_connection_system_internal_data_source"
    )
    assert connection["plugin_code"] == "internal_data_source"
    assert connection["name"] == "内部业务数据连接"
    assert connection["endpoint_url"] == "internal://e-ai-brain/business-data"

    actions_response = client.get("/api/system/plugin-actions", headers=admin_headers)
    assert actions_response.status_code == 200, actions_response.text
    actions = actions_response.json()["data"]["items"]
    action = next(
        item for item in actions if item["id"] == "plugin_action_system_internal_data_source_query"
    )
    assert action["connection_id"] == connection["id"]
    assert action["code"] == "query_internal_business_data"
    assert action["request_config"] == {"tool_name": "internal_data_source.query"}
    assert action["input_schema"]["required"] == ["source_types"]


def test_internal_data_source_connection_and_action_read_business_data():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)
    store = app.state.store
    store.products["product_sql"] = {
        "code": "AI-BRAIN",
        "id": "product_sql",
        "name": "AI Brain",
        "owner_team": "平台研发",
        "status": "active",
    }
    store.requirements["requirement_sql"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "id": "requirement_sql",
        "priority": "P0",
        "product_id": "product_sql",
        "source": "user_feedback",
        "status": "planned",
        "title": "提升用户洞察抽取质量",
    }
    store.bugs["bug_sql"] = {
        "created_at": "2026-06-11T00:00:00+00:00",
        "id": "bug_sql",
        "product_id": "product_sql",
        "severity": "critical",
        "source": "manual_test",
        "status": "open",
        "title": "洞察同步失败",
    }
    store.user_feedback["feedback_sql"] = {
        "content": "每周洞察需要自动聚合需求和缺陷风险。",
        "created_at": "2026-06-12T00:00:00+00:00",
        "feedback_type": "需求建议",
        "id": "feedback_sql",
        "product_id": "product_sql",
        "status": "new",
        "user_id": "user_001",
    }

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {},
            "auth_type": "none",
            "endpoint_url": "",
            "environment": "prod",
            "name": "内部业务数据连接",
            "plugin_id": "plugin_standard_internal_data_source",
            "request_config": {
                "query": {
                    "field_mode": "summary",
                    "limit": 50,
                    "source_types": ["user_insights", "requirements", "products", "bugs"],
                    "window_end": "20260630",
                    "window_start": "20260601",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    )
    assert connection.status_code == 200, connection.text
    connection_data = connection.json()["data"]
    assert connection_data["endpoint_url"] == "internal://e-ai-brain/business-data"

    test_response = client.post(
        f"/api/system/plugin-connections/{connection_data['id']}/test",
        headers=admin_headers,
    )
    assert test_response.status_code == 200, test_response.text
    test_data = test_response.json()["data"]
    assert test_data["status"] == "succeeded"
    assert test_data["request_summary"]["method"] == "INTERNAL_READ"
    assert test_data["request_summary"]["internal_preview"]["source_types"] == [
        "user_insights",
        "requirements",
        "products",
        "bugs",
    ]
    assert test_data["response_summary"]["json"]["source_counts"] == {
        "bugs": 1,
        "products": 1,
        "requirements": 1,
        "user_insights": 1,
    }
    assert test_data["action_template_draft"]["action_type"] == "internal_query"

    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "internal_query",
            "code": "query_internal_business_data",
            "connection_id": connection_data["id"],
            "name": "读取内部业务数据",
            "plugin_id": "plugin_standard_internal_data_source",
            "request_config": {"tool_name": "internal_data_source.query"},
            "result_mapping": {"records_imported_path": "$.json.row_count"},
            "status": "active",
        },
        headers=admin_headers,
    )
    assert action.status_code == 200, action.text
    action_data = action.json()["data"]

    invocation = client.post(
        f"/api/system/plugin-actions/{action_data['id']}/invoke",
        json={"input_payload": {"source_types": ["requirements"], "timezone": "UTC"}},
        headers=admin_headers,
    )
    assert invocation.status_code == 200, invocation.text
    invocation_data = invocation.json()["data"]
    assert invocation_data["status"] == "succeeded"
    assert invocation_data["response_summary"]["json"]["source_counts"] == {
        "requirements": 1,
    }
    assert invocation_data["request_summary"]["request_preview"]["method"] == "INTERNAL_READ"


def test_internal_data_source_requires_source_permissions_and_respects_product_scope():
    app.state.store.reset()
    store = app.state.store
    store.products["product_sql"] = {
        "code": "VISIBLE",
        "id": "product_sql",
        "name": "可见产品",
        "status": "active",
    }
    store.products["product_hidden"] = {
        "code": "HIDDEN",
        "id": "product_hidden",
        "name": "不可见产品",
        "status": "active",
    }
    store.requirements["requirement_visible"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "description": "受限用户不应默认读取需求详情描述",
        "id": "requirement_visible",
        "product_id": "product_sql",
        "raw_payload": {"secret": "requirement-secret"},
        "source": "user_feedback",
        "status": "planned",
        "title": "可见需求",
    }
    store.requirements["requirement_hidden"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "id": "requirement_hidden",
        "product_id": "product_hidden",
        "source": "user_feedback",
        "status": "planned",
        "title": "不可见需求",
    }
    result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "limit": 20,
                "source_types": ["products", "requirements"],
            },
        },
        user=SCOPED_PLUGIN_MANAGER_USER,
    )
    assert result["datasets"] == {"products": [], "requirements": []}
    assert result["source_counts"] == {"products": 0, "requirements": 0}
    assert [issue["missing_permission"] for issue in result["access_issues"]] == [
        "product.read",
        "requirement.read",
    ]
    assert result["schemas"]["products"]["access_status"] == "denied"
    assert result["schemas"]["products"]["fields"] == []
    assert result["schemas"]["requirements"]["access_status"] == "denied"
    assert result["schemas"]["requirements"]["fields"] == []

    scoped_reader = {
        **SCOPED_PLUGIN_MANAGER_USER,
        "permissions": ["product.read", "requirement.read"],
    }
    result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "limit": 20,
                "source_types": ["products", "requirements"],
            },
        },
        user=scoped_reader,
    )
    assert [row["id"] for row in result["datasets"]["products"]] == ["product_sql"]
    assert [row["id"] for row in result["datasets"]["requirements"]] == [
        "requirement_visible",
    ]
    assert result["access_issues"] == []
    assert result["schemas"]["products"]["access_status"] == "granted"
    assert "description" not in result["datasets"]["requirements"][0]
    assert "raw_payload" not in result["datasets"]["requirements"][0]
    assert result["schemas"]["requirements"]["field_mode"] == "detail"
    assert "description" not in result["schemas"]["requirements"]["fields"]


def test_internal_data_source_window_filter_scans_beyond_first_limited_page():
    app.state.store.reset()
    store = app.state.store
    store.products["product_sql"] = {
        "code": "VISIBLE",
        "id": "product_sql",
        "name": "可见产品",
        "status": "active",
    }
    store.requirements["requirement_new_outside_window"] = {
        "created_at": "2026-06-30T00:00:00+00:00",
        "id": "requirement_new_outside_window",
        "product_id": "product_sql",
        "status": "planned",
        "title": "窗口外较新需求",
    }
    store.requirements["requirement_old_inside_window"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "id": "requirement_old_inside_window",
        "product_id": "product_sql",
        "status": "planned",
        "title": "窗口内较旧需求",
    }

    result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "limit": 1,
                "source_types": ["requirements"],
                "window_end": "2026-06-15",
                "window_start": "2026-06-01",
            },
        },
        user={
            **SCOPED_PLUGIN_MANAGER_USER,
            "permissions": ["requirement.read"],
        },
    )

    assert [row["id"] for row in result["datasets"]["requirements"]] == [
        "requirement_old_inside_window",
    ]


def test_internal_data_source_supports_source_filters_and_field_permissions():
    app.state.store.reset()
    store = app.state.store
    store.products["product_sql"] = {
        "code": "VISIBLE",
        "id": "product_sql",
        "name": "可见产品",
        "status": "active",
    }
    store.requirements["requirement_planned"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "description": "计划中需求详情",
        "id": "requirement_planned",
        "product_id": "product_sql",
        "source": "user_feedback",
        "status": "planned",
        "title": "计划中需求",
    }
    store.requirements["requirement_draft"] = {
        "created_at": "2026-06-10T00:00:00+00:00",
        "description": "草稿需求详情",
        "id": "requirement_draft",
        "product_id": "product_sql",
        "source": "user_feedback",
        "status": "draft",
        "title": "草稿需求",
    }
    store.bugs["bug_critical"] = {
        "created_at": "2026-06-11T00:00:00+00:00",
        "description": "严重缺陷详情",
        "id": "bug_critical",
        "product_id": "product_sql",
        "raw_payload": {"secret": "bug-secret"},
        "severity": "critical",
        "source": "manual_test",
        "status": "open",
        "title": "严重缺陷",
    }
    store.bugs["bug_low"] = {
        "created_at": "2026-06-11T00:00:00+00:00",
        "description": "低级缺陷详情",
        "id": "bug_low",
        "product_id": "product_sql",
        "severity": "low",
        "source": "manual_test",
        "status": "open",
        "title": "低级缺陷",
    }

    result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "source_filters": {
                    "bugs": {"severity": "critical"},
                    "requirements": {"status": "planned"},
                },
                "source_types": ["requirements", "bugs"],
            },
        },
        user=ADMIN_SERVICE_USER,
    )

    assert [row["id"] for row in result["datasets"]["requirements"]] == [
        "requirement_planned",
    ]
    assert [row["id"] for row in result["datasets"]["bugs"]] == ["bug_critical"]
    assert result["datasets"]["requirements"][0]["description"] == "计划中需求详情"
    assert result["datasets"]["bugs"][0]["raw_payload"] == {"secret": "bug-secret"}
    assert result["filters"]["source_filters"] == {
        "bugs": {"severity": "critical"},
        "requirements": {"status": "planned"},
    }
    assert "description" in result["schemas"]["requirements"]["fields"]

    stale_filter_result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "source_filters": {
                    "bugs": {"severity": "critical"},
                    "requirements": {"status": "planned"},
                },
                "source_types": ["requirements"],
            },
        },
        user=ADMIN_SERVICE_USER,
    )
    assert list(stale_filter_result["datasets"]) == ["requirements"]
    assert "bugs" not in stale_filter_result["source_counts"]
    assert stale_filter_result["filters"]["source_filters"] == {
        "requirements": {"status": "planned"},
    }

    duplicate_source_result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "source_filters": {
                    "bugs": {"severity": "critical"},
                    "requirements": {"status": "planned"},
                },
                "source_types": ["requirements", "requirements", "bugs", "bugs"],
            },
        },
        user=ADMIN_SERVICE_USER,
    )
    assert duplicate_source_result["source_types"] == ["requirements", "bugs"]
    assert list(duplicate_source_result["datasets"]) == ["requirements", "bugs"]
    assert duplicate_source_result["source_counts"] == {
        "requirements": 1,
        "bugs": 1,
    }

    detail_permission_result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={
            "query": {
                "field_mode": "detail",
                "source_types": ["requirements"],
            },
        },
        user={
            "id": "internal_data_source_detail_reader",
            "permissions": ["requirement.read", "system.internal_data_source.detail"],
            "roles": [],
            "scope_summary": [
                {
                    "access_level": "read",
                    "scope_id": "product_sql",
                    "scope_type": "product",
                }
            ],
        },
    )
    assert "description" in detail_permission_result["schemas"]["requirements"]["fields"]
    assert detail_permission_result["datasets"]["requirements"][0]["description"] in {
        "计划中需求详情",
        "草稿需求详情",
    }

    default_source_result = read_internal_data_source(
        current_store=store,
        input_payload={},
        request_config={"query": {"field_mode": "summary"}},
        user=ADMIN_SERVICE_USER,
    )
    assert default_source_result["source_types"] == list(INTERNAL_DATA_SOURCE_DEFAULT_TYPES)


def test_plugin_request_config_replaces_path_templates_from_connection_params():
    connection = {
        "endpoint_url": "https://api.github.com",
        "request_config": {
            "query": {
                "owner": "acme",
                "repo": "ai-brain",
            },
        },
    }
    action = {
        "request_config": {
            "method": "GET",
            "path": "/repos/{{owner}}/{{repo}}/code-scanning/alerts",
            "query": {
                "per_page": 100,
                "state": "open",
            },
        },
    }

    request_config = resolve_plugin_request_config(connection, action)

    assert request_config["path"] == "/repos/acme/ai-brain/code-scanning/alerts"
    assert request_config["query"] == {
        "owner": "acme",
        "per_page": 100,
        "repo": "ai-brain",
        "state": "open",
    }


def test_ai_executor_runners_include_system_default_model_gateway_executor():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.get(
        "/api/system/ai-executor-runners",
        headers=admin_headers,
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    runners = {item["id"]: item for item in payload["items"]}
    system_runner = runners["ai_executor_runner_system_default"]
    assert system_runner["name"] == "系统默认执行器"
    assert system_runner["protocol"] == "model_gateway"
    assert system_runner["endpoint_url"] == "model-gateway://default"
    assert system_runner["executor_types"] == ["model_gateway"]
    assert system_runner["workspace_roots"] == ["*"]
    assert system_runner["health_status"] == "managed"
    assert system_runner["health_alert"] is None
    assert system_runner["metadata"]["is_system"] is True
    assert system_runner["token_configured"] is False
    assert "无需启动本地 Runner" in system_runner["setup_command"]
    assert payload["total"] == len(payload["items"])

    delete_response = client.delete(
        "/api/system/ai-executor-runners/ai_executor_runner_system_default",
        headers=admin_headers,
    )

    assert delete_response.status_code == 409
    assert delete_response.json()["detail"]["code"] == "AI_EXECUTOR_SYSTEM_RUNNER_LOCKED"


def test_ai_executor_runner_list_supports_server_pagination_sort_filters_and_observability():
    repository = FakePluginPagingRepository()
    current_store = SimpleNamespace(repository=repository, ai_executor_tasks={})

    response = list_ai_executor_runners_response(
        current_store=current_store,
        executor_type="codex",
        keyword="Repo",
        page=2,
        page_size=1,
        protocol="runner_polling",
        sort_by="name",
        sort_order="asc",
        started_at=None,
        status="active",
        user=ADMIN_SERVICE_USER,
    )

    runner_item = response["items"][0]
    assert runner_item["id"] == "ai_executor_runner_repo_page"
    assert runner_item["token_configured"] is True
    assert "token_hash" not in runner_item
    assert runner_item["health_alert"]["code"] == "runner_heartbeat_timeout"
    assert runner_item["health_alert"]["severity"] == "critical"
    assert runner_item["health_alert"]["heartbeat_timeout_seconds"] == 120
    assert "Runner 心跳超时" in runner_item["health_alert"]["message"]
    assert runner_item["queue_summary"]["total"] == 0
    assert runner_item["queue_summary"]["available_slots"] == 1
    assert response["page"] == 2
    assert response["page_size"] == 1
    assert response["total"] == 2
    assert response["query"]["name"] == "ai_executor_runners"
    assert response["performance"]["p95_target_ms"] == 400
    assert repository.ai_executor_runner_count_kwargs == {
        "executor_type": "codex",
        "keyword": "Repo",
        "protocol": "runner_polling",
        "status": "active",
    }
    assert repository.ai_executor_runner_page_kwargs == {
        "executor_type": "codex",
        "keyword": "Repo",
        "limit": 1,
        "offset": 1,
        "protocol": "runner_polling",
        "sort_by": "name",
        "sort_order": "asc",
        "status": "active",
    }


def test_ai_executor_runner_readiness_blocks_reserved_protocol_until_adapter_exists():
    app.state.store.reset()
    admin_headers = auth_headers()

    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["codex"],
            "name": "WebSocket 预留执行器",
            "protocol": "runner_websocket",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]

    listed_runners = client.get(
        "/api/system/ai-executor-runners",
        headers=admin_headers,
    ).json()["data"]
    listed_runner = next(item for item in listed_runners["items"] if item["id"] == runner["id"])
    protocol_control = next(
        control
        for control in listed_runner["readiness_summary"]["controls"]
        if control["key"] == "protocol_adapter"
    )

    assert listed_runner["readiness_summary"]["readiness_status"] == "blocked"
    assert protocol_control["label"] == "协议适配"
    assert protocol_control["status"] == "blocked"
    assert "协议预留" in protocol_control["reason"]
    assert "runner_polling" in protocol_control["reason"]


def test_ai_executor_runner_test_endpoint_reports_managed_and_runner_health():
    app.state.store.reset()
    admin_headers = auth_headers()

    system_response = client.post(
        "/api/system/ai-executor-runners/ai_executor_runner_system_default/test",
        headers=admin_headers,
    )
    assert system_response.status_code == 200
    system_payload = system_response.json()["data"]
    assert system_payload["runner_id"] == "ai_executor_runner_system_default"
    assert system_payload["status"] == "succeeded"
    assert system_payload["health_status"] == "managed"
    assert system_payload["runner"]["token_configured"] is False
    assert any(
        item["name"] == "system_managed" and item["status"] == "succeeded"
        for item in system_payload["diagnostics"]
    )

    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["codex"],
            "name": "Zeek Mac 本地执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]

    cold_response = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/test",
        headers=admin_headers,
    )
    assert cold_response.status_code == 200
    cold_payload = cold_response.json()["data"]
    assert cold_payload["status"] == "failed"
    assert cold_payload["health_status"] == "never_connected"
    assert cold_payload["runner"]["health_alert"]["code"] == "runner_never_connected"
    assert "启动本地 Runner" in cold_payload["runner"]["health_alert"]["message"]
    assert any(
        item["name"] == "runner_heartbeat" and item["status"] == "failed"
        for item in cold_payload["diagnostics"]
    )
    assert "runner_token" not in cold_payload["runner"]
    assert "token_hash" not in cold_payload["runner"]

    heartbeat = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {"codex_path": "/usr/local/bin/codex"}},
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert heartbeat.status_code == 200

    healthy_response = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/test",
        headers=admin_headers,
    )
    assert healthy_response.status_code == 200
    healthy_payload = healthy_response.json()["data"]
    assert healthy_payload["status"] == "succeeded"
    assert healthy_payload["health_status"] == "online"
    assert healthy_payload["runner"]["health_alert"] is None
    assert any(
        item["name"] == "runner_heartbeat" and item["status"] == "succeeded"
        for item in healthy_payload["diagnostics"]
    )


def test_ai_executor_runner_registers_an_immutable_attestation_key_before_activation():
    app.state.store.reset()
    admin_headers = auth_headers()
    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["codex"],
            "name": "可信编码 Runner",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "trust_boundary_id": "coding-boundary-a",
            "trust_domain": "coding",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    public_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    encoded_public_key = base64.b64encode(public_key).decode("ascii")

    registration = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/attestation-key",
        json={"attestation_public_key": encoded_public_key},
        headers={"X-Runner-Token": "runner-secret"},
    )

    assert registration.status_code == 200
    registered = registration.json()["data"]
    assert registered["attestation_public_key"] == encoded_public_key
    assert registered["attestation_status"] == "pending"
    assert registered["attestation_key_fingerprint"]

    activated = client.patch(
        f"/api/system/ai-executor-runners/{runner['id']}",
        json={"attestation_status": "active"},
        headers=admin_headers,
    )

    assert activated.status_code == 200
    assert activated.json()["data"]["attestation_status"] == "active"

    replacement_key = base64.b64encode(
        Ed25519PrivateKey.generate().public_key().public_bytes_raw(),
    ).decode("ascii")
    replacement = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/attestation-key",
        json={"attestation_public_key": replacement_key},
        headers={"X-Runner-Token": "runner-secret"},
    )

    assert replacement.status_code == 409
    assert replacement.json()["detail"]["code"] == "AI_EXECUTOR_ATTESTATION_KEY_IMMUTABLE"


def test_ai_executor_action_invokes_system_default_model_gateway_executor(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)
    captured_tasks = []

    def fake_call_model_gateway_for_task(
        current_store,
        *,
        code_review_payload=None,
        opener=None,
        task,
    ):
        captured_tasks.append(task)
        log = {
            "config_id": "model_gateway_default",
            "id": current_store.new_id("model_gateway_log"),
            "latency_ms": 8,
            "model": "system-default-chat",
            "provider": "openai_compatible",
            "status": "succeeded",
            "task_id": task["id"],
        }
        current_store.model_gateway_logs.append(log)
        return {"summary": "默认模型已完成分析", "insights": ["发现 1 个可优化项"]}, log

    monkeypatch.setattr(
        plugin_services,
        "call_model_gateway_for_task",
        fake_call_model_gateway_for_task,
        raising=False,
    )

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "model-gateway://default",
            "environment": "prod",
            "name": "系统默认模型执行器",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "model_gateway",
                    "instruction_timeout_seconds": 600,
                    "runner_id": "ai_executor_runner_system_default",
                    "workspace_root": "/workspace",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "run_system_model_instruction",
            "connection_id": connection["id"],
            "name": "系统默认模型执行",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "分析输入数据并输出结构化结论。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"rows": [{"feedback": "导出体验慢"}]}},
        headers=admin_headers,
    )

    assert invoked.status_code == 200
    log = invoked.json()["data"]
    assert log["status"] == "succeeded"
    response_json = log["response_summary"]["json"]
    assert response_json["executor_type"] == "model_gateway"
    assert response_json["runner_id"] == "ai_executor_runner_system_default"
    assert response_json["status"] == "succeeded"
    assert response_json["model_gateway_called"] is True
    assert response_json["result_json"]["summary"] == "默认模型已完成分析"
    runner_node = log["response_summary"]["runner"]
    assert runner_node["status"] == "succeeded"
    assert runner_node["result_json"]["insights"] == ["发现 1 个可优化项"]
    assert captured_tasks[0]["task_type"] == "ai_executor_instruction"
    assert captured_tasks[0]["input_json"]["instruction"] == "分析输入数据并输出结构化结论。"
    assert captured_tasks[0]["input_json"]["input_payload"]["rows"][0]["feedback"] == "导出体验慢"


def test_ai_executor_runner_polling_lifecycle_supports_openclaw_tasks():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["codex", "openclaw"],
            "name": "Zeek Mac 本地执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]
    assert runner["executor_types"] == ["codex", "openclaw"]
    assert runner["runner_token"] == "runner-secret"
    assert runner["token_configured"] is True
    assert "token_hash" not in runner

    bad_heartbeat = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {"codex_path": "/Applications/Codex.app/Contents/Resources/codex"}},
        headers={"X-Runner-Token": "wrong"},
    )
    assert bad_heartbeat.status_code == 401
    assert bad_heartbeat.json()["detail"]["code"] == "AI_EXECUTOR_RUNNER_TOKEN_INVALID"

    heartbeat = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={
            "metadata": {
                "command_allowlist_enforced": True,
                "instruction_passed_via_stdin": True,
                "openclaw_path": "/usr/local/bin/openclaw",
                "process_group_isolation": True,
                "server_high_risk_approval_required": True,
                "shell_disabled": True,
                "terminate_process_tree_on_timeout": True,
                "workspace_roots_enforced": True,
            },
        },
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert heartbeat.status_code == 200
    assert heartbeat.json()["data"]["metadata"]["openclaw_path"] == "/usr/local/bin/openclaw"
    assert heartbeat.json()["data"]["last_heartbeat_at"]

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "environment": "dev",
            "name": "本地 OpenClaw Runner",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "instruction_timeout_seconds": 900,
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "run_openclaw_instruction",
            "connection_id": connection["id"],
            "name": "OpenClaw 执行指令",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "扫描仓库质量、安全和规范问题，输出 JSON。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual"}},
        headers=admin_headers,
    )
    assert invoked.status_code == 200
    log = invoked.json()["data"]
    assert log["status"] == "succeeded"
    assert log["response_summary"]["json"]["executor_type"] == "openclaw"
    assert log["response_summary"]["json"]["status"] == "queued"
    task_id = log["response_summary"]["json"]["runner_task_id"]

    claimed = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert claimed.status_code == 200
    task = claimed.json()["data"]["task"]
    assert task["id"] == task_id
    assert task["executor_type"] == "openclaw"
    assert task["instruction"].startswith("扫描仓库质量")
    assert task["plugin_invocation_log_id"] == log["id"]

    running_log = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/logs",
        json={
            "logs": [{"level": "info", "message": "openclaw started"}],
            "runner_id": runner["id"],
            "status": "running",
        },
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert running_log.status_code == 200

    completed = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/complete",
        json={
            "logs": [{"level": "info", "message": "openclaw finished"}],
            "result_json": {"finding_count": 0, "summary": "未发现高风险问题"},
            "runner_id": runner["id"],
            "status": "succeeded",
        },
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert completed.status_code == 200
    completed_task = completed.json()["data"]["task"]
    assert completed_task["status"] == "succeeded"
    assert completed_task["result_json"]["summary"] == "未发现高风险问题"
    assert [entry["message"] for entry in completed_task["logs"]] == [
        "openclaw started",
        "openclaw finished",
    ]

    failed_invocation = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual-failed"}},
        headers=admin_headers,
    )
    assert failed_invocation.status_code == 200
    failed_task_id = failed_invocation.json()["data"]["response_summary"]["json"]["runner_task_id"]
    failed_claim = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert failed_claim.status_code == 200
    assert failed_claim.json()["data"]["task"]["id"] == failed_task_id
    failed_completion = client.post(
        f"/api/system/ai-executor-tasks/{failed_task_id}/complete",
        json={
            "error_code": "OPENCLAW_FAILED",
            "error_message": "OpenClaw 命令执行失败",
            "logs": [{"level": "error", "message": "openclaw failed"}],
            "result_json": {"summary": "执行失败"},
            "runner_id": runner["id"],
            "status": "failed",
        },
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert failed_completion.status_code == 200

    listed_runners = client.get(
        "/api/system/ai-executor-runners",
        headers=admin_headers,
    ).json()["data"]
    assert listed_runners["total"] == 2
    listed_runner = next(item for item in listed_runners["items"] if item["id"] == runner["id"])
    assert listed_runner["token_configured"] is True
    assert listed_runner["health_status"] == "online"
    assert isinstance(listed_runner["heartbeat_age_seconds"], int)
    assert "ai-brain-runner" in listed_runner["setup_command"]
    assert listed_runner["queue_summary"]["total"] == 2
    assert listed_runner["queue_summary"]["succeeded"] == 1
    assert listed_runner["queue_summary"]["failed"] == 1
    assert listed_runner["queue_summary"]["failed_total"] == 1
    assert listed_runner["queue_summary"]["running_total"] == 0
    assert listed_runner["queue_summary"]["available_slots"] == 1
    readiness = listed_runner["readiness_summary"]
    assert readiness["readiness_status"] == "attention"
    assert readiness["satisfied_count"] == 12
    assert readiness["attention_count"] == 1
    assert readiness["missing_count"] == 0
    assert readiness["blocked_count"] == 0
    assert [control["key"] for control in readiness["controls"]] == [
        "runner_registration",
        "protocol_adapter",
        "heartbeat",
        "runner_token",
        "workspace_whitelist",
        "command_allowlist",
        "command_shell_disabled",
        "sandbox_permission_boundary",
        "queue_capacity",
        "timeout_guard",
        "log_streaming",
        "completion_callback",
        "approval_gate",
    ]
    assert readiness["controls"][1]["label"] == "协议适配"
    assert readiness["controls"][1]["status"] == "satisfied"
    assert "polling 协议" in readiness["controls"][1]["reason"]
    assert readiness["controls"][2]["label"] == "心跳在线"
    assert readiness["controls"][2]["status"] == "satisfied"
    assert readiness["controls"][5]["label"] == "命令白名单"
    assert readiness["controls"][5]["status"] == "satisfied"
    assert readiness["controls"][6]["label"] == "禁用 shell 执行"
    assert readiness["controls"][6]["status"] == "satisfied"
    assert readiness["controls"][7]["label"] == "沙箱权限边界"
    assert readiness["controls"][7]["status"] == "satisfied"
    assert readiness["controls"][-1]["label"] == "高风险操作审批"
    assert readiness["controls"][-1]["status"] == "needs_review"
    assert "审批写回" in readiness["controls"][-1]["reason"]
    assert "完整人工审批流仍需继续接入" not in readiness["controls"][-1]["reason"]
    assert readiness["controls"][-1]["required"] is False
    latest_failure = listed_runner["queue_summary"]["latest_failure"]
    assert latest_failure["error_code"] == "OPENCLAW_FAILED"
    assert latest_failure["error_message"] == "OpenClaw 命令执行失败"
    assert latest_failure["id"] == failed_task_id
    assert latest_failure["status"] == "failed"
    assert latest_failure["finished_at"]
    assert latest_failure["updated_at"]


def test_ai_executor_runner_workspace_whitelist_allows_descendants_and_rejects_claim_drift():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "name": "OpenClaw 工作区白名单执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source"],
        },
        headers=admin_headers,
    ).json()["data"]
    client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {"pid": 789}},
        headers={"X-Runner-Token": "runner-secret"},
    )
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "name": "OpenClaw 子仓库连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_workspace_whitelist",
            "connection_id": connection["id"],
            "name": "OpenClaw 工作区白名单",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "验证工作区白名单后执行扫描。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "workspace-whitelist"}},
        headers=admin_headers,
    )
    assert invoked.status_code == 200
    task_id = invoked.json()["data"]["response_summary"]["json"]["runner_task_id"]

    updated_runner = client.patch(
        f"/api/system/ai-executor-runners/{runner['id']}",
        json={"workspace_roots": ["/tmp/locked"]},
        headers=admin_headers,
    )
    assert updated_runner.status_code == 200

    claim = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert claim.status_code == 200
    assert claim.json()["data"]["task"] is None

    logs = client.get(
        f"/api/system/ai-executor-tasks/{task_id}/logs",
        headers=admin_headers,
    ).json()["data"]
    assert logs["task"]["status"] == "failed"
    assert logs["task"]["error_code"] == "AI_EXECUTOR_WORKSPACE_NOT_ALLOWED"
    assert logs["logs"][-1]["level"] == "error"
    assert "/tmp/locked" in logs["logs"][-1]["message"]

    blocked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "workspace-rejected"}},
        headers=admin_headers,
    )
    assert blocked.status_code == 502
    assert blocked.json()["detail"]["code"] == "AI_EXECUTOR_WORKSPACE_NOT_ALLOWED"
    assert blocked.json()["detail"]["workspace_roots"] == ["/tmp/locked"]


def test_ai_executor_runner_blocks_high_risk_instruction_before_queue():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "name": "OpenClaw 高风险拦截执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "name": "OpenClaw 高风险连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_high_risk_instruction",
            "connection_id": connection["id"],
            "name": "OpenClaw 高风险指令",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "完成检查后执行 git push origin main。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual"}},
        headers=admin_headers,
    )

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "AI_EXECUTOR_APPROVAL_REQUIRED"
    assert detail["risk_level"] == "high"
    assert detail["blocked_operations"] == ["git_push_or_merge"]
    assert detail["approval_request"]["status"] == "approval_required"
    assert detail["approval_request"]["title"] == "AI 执行器高风险操作审批"
    assert detail["approval_request"]["next_action"] == "create_platform_human_approval"
    assert detail["approval_request"]["approval_template"] == {
        "approved": True,
        "approved_operations": ["git_push_or_merge"],
        "mode": "platform_human_approval",
        "policy_version": "runner_safety_v1",
    }
    assert detail["approval_request"]["action_id"] == action["id"]
    assert detail["approval_request"]["connection_id"] == connection["id"]
    assert detail["approval_request"]["executor_type"] == "openclaw"
    assert detail["approval_request"]["runner_id"] == runner["id"]
    assert detail["approval_request"]["workspace_root"] == "/Users/zeek/source/e-ai-brain"
    assert detail["approval_request"]["approval_request_id"].startswith(
        "ai_executor_approval_request",
    )
    approval_request_id = detail["approval_request"]["approval_request_id"]
    assert detail["safety"]["status"] == "blocked"
    assert detail["safety"]["execution_allowed"] is False
    assert detail["approval"]["missing_fields"] == [
        "approval_id",
        "approved",
        "approved_at",
        "approved_by",
        "approved_operations",
        "expires_at",
        "mode",
        "policy_version",
    ]
    assert app.state.store.ai_executor_tasks == {}
    approval_requests = app.state.store.ai_executor_approval_requests
    assert list(approval_requests) == [approval_request_id]
    assert approval_requests[approval_request_id]["status"] == "pending"
    assert approval_requests[approval_request_id]["blocked_operations"] == [
        "git_push_or_merge",
    ]
    approval_request_list = client.get(
        "/api/system/ai-executor-approval-requests?status=pending",
        headers=admin_headers,
    ).json()["data"]
    assert approval_request_list["total"] == 1
    assert approval_request_list["items"][0]["id"] == approval_request_id
    assert approval_request_list["items"][0]["action_id"] == action["id"]
    assert approval_request_list["items"][0]["runner_id"] == runner["id"]
    audit_events = client.get(
        (
            "/api/audit/events?event_type=ai_executor_task.approval_requested"
            f"&subject_id={runner['id']}"
        ),
        headers=admin_headers,
    ).json()["data"]["items"]
    assert len(audit_events) == 1
    assert (
        audit_events[0]["payload"]["approval_request"]["approval_request_id"]
        == (detail["approval_request"]["approval_request_id"])
    )
    assert audit_events[0]["payload"]["blocked_operations"] == ["git_push_or_merge"]
    assert audit_events[0]["payload"]["action_id"] == action["id"]
    assert audit_events[0]["payload"]["connection_id"] == connection["id"]

    approval_response = client.post(
        f"/api/system/ai-executor-approval-requests/{approval_request_id}/approve",
        json={
            "expires_at": "2099-01-01T00:00:00+00:00",
            "reason": "允许本次受控 Runner 高风险操作",
        },
        headers=admin_headers,
    )
    assert approval_response.status_code == 200
    approval_payload = approval_response.json()["data"]
    approval = approval_payload["approval"]
    assert approval["approval_request_id"] == detail["approval_request"]["approval_request_id"]
    assert approval["approved"] is True
    assert approval["approved_by"] == "user_admin"
    assert approval["approved_operations"] == ["git_push_or_merge"]
    assert approval["mode"] == "platform_human_approval"
    assert approval["policy_version"] == "runner_safety_v1"
    assert approval_payload["approval_request"]["status"] == "approved"
    assert approval_payload["approval_request"]["approval"] == approval
    assert approval_payload["action"]["request_config"]["ai_executor_approval"] == approval
    approved_request_list = client.get(
        "/api/system/ai-executor-approval-requests?status=approved",
        headers=admin_headers,
    ).json()["data"]
    assert approved_request_list["total"] == 1
    assert approved_request_list["items"][0]["approval"]["approval_id"] == approval["approval_id"]

    approved_response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual"}},
        headers=admin_headers,
    )
    assert approved_response.status_code == 200
    approved_summary = approved_response.json()["data"]["response_summary"]["json"]
    approved_task = app.state.store.ai_executor_tasks[approved_summary["runner_task_id"]]
    assert approved_task["status"] == "queued"
    assert (
        approved_task["request_config"]["ai_executor_safety"]["approval"]["approval_request_id"]
        == detail["approval_request"]["approval_request_id"]
    )
    approval_audit_events = client.get(
        (
            "/api/audit/events?event_type=plugin_action.ai_executor_approved"
            f"&subject_id={action['id']}"
        ),
        headers=admin_headers,
    ).json()["data"]["items"]
    assert len(approval_audit_events) == 1
    assert approval_audit_events[0]["payload"]["approved_operations"] == [
        "git_push_or_merge",
    ]


def test_generic_ai_executor_approval_rejects_rd_collaboration_gate() -> None:
    app.state.store.reset()
    admin_headers = auth_headers()
    approval_request_id = "rd-runner-safety:work-sensitive:attempt:1"
    approval_request = {
        "approval_request_id": approval_request_id,
        "attempt_no": 1,
        "blocked_operations": ["git_push_or_merge"],
        "policy_version": "runner_safety_v1",
        "source": "rd_collaboration_work_item",
        "work_item_id": "work-sensitive",
    }
    record = {
        "id": approval_request_id,
        "approval": {},
        "approval_request": approval_request,
        "blocked_operations": ["git_push_or_merge"],
        "executor_type": "codex",
        "requested_by": "user_owner",
        "runner_id": "runner-sensitive",
        "status": "pending",
        "workspace_root": "",
    }
    app.state.store.ai_executor_approval_requests[approval_request_id] = record
    before = deepcopy(record)

    response = client.post(
        f"/api/system/ai-executor-approval-requests/{approval_request_id}/approve",
        json={
            "expires_at": "2099-01-01T00:00:00+00:00",
            "reason": "customer-token=secret /srv/private-workspace",
        },
        headers=admin_headers,
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail | {"trace_id": "trace"} == {
        "code": "RD_COLLABORATION_APPROVAL_DECISION_REQUIRED",
        "message": "Collaboration approval must be resolved through its frozen decision",
        "trace_id": "trace",
    }
    assert app.state.store.ai_executor_approval_requests[approval_request_id] == before
    assert [
        event
        for event in app.state.store.audit_events
        if event["event_type"] != "auth.login.succeeded"
    ] == []


def test_plugin_action_approval_cannot_bypass_rd_collaboration_gate() -> None:
    app.state.store.reset()
    admin_headers = auth_headers()
    approval_request_id = "rd-runner-safety:work-action-bypass:attempt:1"
    app.state.store.ai_executor_approval_requests[approval_request_id] = {
        "id": approval_request_id,
        "approval": {},
        "approval_request": {
            "approval_request_id": approval_request_id,
            "attempt_no": 1,
            "blocked_operations": ["git_push_or_merge"],
            "policy_version": "runner_safety_v1",
            "source": "rd_collaboration_work_item",
            "work_item_id": "work-action-bypass",
        },
        "blocked_operations": ["git_push_or_merge"],
        "executor_type": "codex",
        "requested_by": "user_owner",
        "runner_id": "runner-sensitive",
        "status": "pending",
        "workspace_root": "",
    }
    action = {
        "id": "action-sensitive",
        "plugin_id": "plugin_standard_ai_executor",
        "request_config": {},
        "status": "active",
    }
    app.state.store.plugin_actions[action["id"]] = action
    before_request = deepcopy(app.state.store.ai_executor_approval_requests[approval_request_id])
    before_action = deepcopy(action)

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/ai-executor-approval",
        json={
            "approval_request": {"approval_request_id": approval_request_id},
            "approved_operations": ["git_push_or_merge"],
            "expires_at": "2099-01-01T00:00:00+00:00",
        },
        headers=admin_headers,
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail | {"trace_id": "trace"} == {
        "code": "RD_COLLABORATION_APPROVAL_DECISION_REQUIRED",
        "message": "Collaboration approval must be resolved through its frozen decision",
        "trace_id": "trace",
    }
    assert app.state.store.ai_executor_approval_requests[approval_request_id] == before_request
    assert app.state.store.plugin_actions[action["id"]] == before_action
    assert [
        event
        for event in app.state.store.audit_events
        if event["event_type"] != "auth.login.succeeded"
    ] == []


def test_generic_approval_rejects_reserved_rd_identity_without_source() -> None:
    app.state.store.reset()
    admin_headers = auth_headers()
    approval_request_id = "rd-runner-safety:work-source-less:attempt:2:renewal:1"
    record = {
        "id": approval_request_id,
        "approval": {},
        "approval_request": {
            "approval_request_id": approval_request_id,
            "attempt_no": 2,
            "blocked_operations": ["git_push_or_merge"],
            "policy_version": "runner_safety_v1",
            "renewal_no": 1,
            "work_item_id": "work-source-less",
        },
        "blocked_operations": ["git_push_or_merge"],
        "executor_type": "codex",
        "requested_by": "user_owner",
        "runner_id": "runner-sensitive",
        "status": "pending",
        "workspace_root": "",
    }
    app.state.store.ai_executor_approval_requests[approval_request_id] = record
    before = deepcopy(record)

    response = client.post(
        f"/api/system/ai-executor-approval-requests/{approval_request_id}/approve",
        json={"expires_at": "2099-01-01T00:00:00+00:00"},
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["detail"] | {"trace_id": "trace"} == {
        "code": "RD_COLLABORATION_APPROVAL_DECISION_REQUIRED",
        "message": "Collaboration approval must be resolved through its frozen decision",
        "trace_id": "trace",
    }
    assert app.state.store.ai_executor_approval_requests[approval_request_id] == before
    assert [
        event
        for event in app.state.store.audit_events
        if event["event_type"] != "auth.login.succeeded"
    ] == []


def test_plugin_action_approval_cannot_preseed_reserved_rd_identity_without_source() -> None:
    app.state.store.reset()
    admin_headers = auth_headers()
    approval_request_id = "rd-runner-safety:work-preseed:attempt:1"
    action = {
        "id": "action-reserved-preseed",
        "plugin_id": "plugin_standard_ai_executor",
        "request_config": {},
        "status": "active",
    }
    app.state.store.plugin_actions[action["id"]] = action
    before_action = deepcopy(action)

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/ai-executor-approval",
        json={
            "approval_request": {
                "approval_request_id": approval_request_id,
                "attempt_no": 1,
                "blocked_operations": ["git_push_or_merge"],
                "policy_version": "runner_safety_v1",
                "work_item_id": "work-preseed",
            },
            "approved_operations": ["git_push_or_merge"],
            "expires_at": "2099-01-01T00:00:00+00:00",
        },
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["detail"] | {"trace_id": "trace"} == {
        "code": "RD_COLLABORATION_APPROVAL_DECISION_REQUIRED",
        "message": "Collaboration approval must be resolved through its frozen decision",
        "trace_id": "trace",
    }
    assert app.state.store.plugin_actions[action["id"]] == before_action
    assert approval_request_id not in app.state.store.ai_executor_approval_requests
    assert [
        event
        for event in app.state.store.audit_events
        if event["event_type"] != "auth.login.succeeded"
    ] == []


def test_ai_executor_runner_allows_high_risk_instruction_with_approval_snapshot():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)
    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "name": "OpenClaw 已审批执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "name": "OpenClaw 已审批连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_approved_high_risk_instruction",
            "connection_id": connection["id"],
            "name": "OpenClaw 已审批高风险指令",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "ai_executor_approval": {
                    "approval_id": "runner_approval_001",
                    "approved": True,
                    "approved_at": "2026-07-02T12:00:00+08:00",
                    "approved_by": "security_admin",
                    "approved_operations": ["git_push_or_merge"],
                    "expires_at": "2099-01-01T00:00:00+00:00",
                    "mode": "platform_human_approval",
                    "policy_version": "runner_safety_v1",
                },
                "instruction": "完成检查后执行 git push origin main。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual"}},
        headers=admin_headers,
    )

    assert response.status_code == 200
    response_summary = response.json()["data"]["response_summary"]["json"]
    runner_task_id = response_summary["runner_task_id"]
    task = app.state.store.ai_executor_tasks[runner_task_id]
    safety = task["request_config"]["ai_executor_safety"]
    assert safety["approval_required"] is True
    assert safety["execution_allowed"] is True
    assert safety["status"] == "approved"
    assert safety["approval"]["approval_id"] == "runner_approval_001"
    assert safety["approval"]["approved_by"] == "security_admin"
    assert safety["approval"]["missing_fields"] == []
    assert safety["approval"]["missing_operations"] == []
    assert task["status"] == "queued"

    audit_events = client.get(
        f"/api/audit/events?event_type=ai_executor_task.queued&subject_id={runner_task_id}",
        headers=admin_headers,
    ).json()["data"]["items"]
    assert audit_events[0]["payload"]["approval_id"] == "runner_approval_001"
    assert audit_events[0]["payload"]["approved_by"] == "security_admin"
    assert audit_events[0]["payload"]["approved_operations"] == ["git_push_or_merge"]
    assert audit_events[0]["payload"]["safety_status"] == "approved"


def test_ai_executor_task_list_supports_remote_pagination_sort_and_observability():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "name": "OpenClaw 分页执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "name": "OpenClaw 分页连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_task_page",
            "connection_id": connection["id"],
            "name": "OpenClaw 任务分页",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "输出分页测试任务。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    first_task = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"sequence": 1}},
        headers=admin_headers,
    ).json()["data"]["response_summary"]["json"]["runner_task_id"]
    second_task = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"sequence": 2}},
        headers=admin_headers,
    ).json()["data"]["response_summary"]["json"]["runner_task_id"]

    response = client.get(
        "/api/system/ai-executor-tasks"
        f"?runner_id={runner['id']}&page=1&page_size=1"
        "&sort_by=created_at&sort_order=desc",
        headers=admin_headers,
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["total"] == 2
    assert payload["page"] == 1
    assert payload["page_size"] == 1
    assert payload["items"][0]["id"] == second_task
    assert payload["items"][0]["id"] != first_task
    assert payload["query"]["name"] == "ai_executor_tasks"
    assert payload["query"]["sort_by"] == "created_at"
    assert payload["performance"]["p95_target_ms"] == 400


def test_ai_executor_task_list_rejects_unknown_sort_field():
    app.state.store.reset()
    response = client.get(
        "/api/system/ai-executor-tasks?page=1&page_size=10&sort_by=instruction",
        headers=auth_headers(),
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_ai_executor_runner_install_package_contains_remote_config_skill_and_os_assets():
    app.state.store.reset()
    admin_headers = auth_headers()

    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "endpoint_url": "https://aibrain.example.com/api/system/ai-executor-runners",
            "executor_types": ["codex", "claude", "hermes", "openclaw"],
            "heartbeat_timeout_seconds": 180,
            "max_concurrent_tasks": 2,
            "metadata": {
                "executor_commands": {
                    "claude": "claude",
                    "codex": "codex",
                    "hermes": "hermes",
                    "openclaw": "openclaw",
                },
                "install_mode": "systemd",
                "package_arch": "arm64",
                "target_os": "macos",
            },
            "name": "远程研发执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/data/repos/e-ai-brain", "/data/repos/service-a"],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner_id = created_runner.json()["data"]["id"]

    linux_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package"
        "?target_os=linux&arch=amd64&install_mode=systemd",
        headers=admin_headers,
    )

    assert linux_response.status_code == 200
    assert linux_response.headers["content-type"] == "application/zip"
    assert (
        f"ai-brain-runner-{runner_id}-linux-amd64-systemd.zip"
        in linux_response.headers["content-disposition"]
    )

    with zipfile.ZipFile(BytesIO(linux_response.content)) as archive:
        names = set(archive.namelist())
        assert {
            "README.md",
            "START_STOP.md",
            "ai-brain-runner.env",
            "install.sh",
            "manifest.json",
            "runner_agent.py",
            "runner_config.json",
            "runner_requirements.txt",
            "skills/ai-brain-runner/SKILL.md",
            "systemd/ai-brain-runner.service",
        }.issubset(names)
        env_text = archive.read("ai-brain-runner.env").decode("utf-8")
        install_text = archive.read("install.sh").decode("utf-8")
        config = json.loads(archive.read("runner_config.json").decode("utf-8"))
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        readme_text = archive.read("README.md").decode("utf-8")
        runner_agent_text = archive.read("runner_agent.py").decode("utf-8")
        runner_requirements_text = archive.read("runner_requirements.txt").decode("utf-8")
        start_stop_text = archive.read("START_STOP.md").decode("utf-8")
        skill_text = archive.read("skills/ai-brain-runner/SKILL.md").decode("utf-8")

    assert "START_STOP.md" in readme_text
    assert "runner_agent.py" in readme_text
    assert "`.venv` 并自动安装" in readme_text
    assert "cryptography>=49.0.0" in runner_requirements_text
    assert "AI_BRAIN_RUNNER_PRINT_BACKGROUND_LOGS=true" in readme_text
    compile(runner_agent_text, "runner_agent.py", "exec")
    assert 'f"{API_ROOT}/ai-executor-tasks/claim"' in runner_agent_text
    assert 'f"{API_ROOT}/ai-executor-tasks/{task_id}/runner-status' in runner_agent_text
    assert 'f"{API_ROOT}/ai-executor-tasks/{task_id}/complete"' in runner_agent_text
    assert "subprocess.Popen" in runner_agent_text
    assert "queue.Queue" in runner_agent_text
    assert "_task_status" in runner_agent_text
    assert "CANCEL_CHECK_INTERVAL_SECONDS" in runner_agent_text
    assert "SERVER_TERMINAL_STATUSES" in runner_agent_text
    assert "_flush_log_batch" in runner_agent_text
    assert "AI_BRAIN_RUNNER_PRINT_BACKGROUND_LOGS" in runner_agent_text
    assert "_print_local_log" in runner_agent_text
    assert "LOCAL_CONSOLE_LOGS" in runner_agent_text
    assert "flush=True" in runner_agent_text
    assert "local_echo=False" in runner_agent_text
    assert "_process_group_popen_kwargs" in runner_agent_text
    assert "_terminate_process_tree" in runner_agent_text
    assert "_prepare_isolated_workspace" in runner_agent_text
    assert "_finalize_workspace_decisions" in runner_agent_text
    assert "_merge_isolated_workspace" in runner_agent_text
    assert "_discard_isolated_workspace" in runner_agent_text
    assert "retained_after_cancel" in runner_agent_text
    assert "retained_after_timeout" in runner_agent_text
    assert "git worktree add" in runner_agent_text
    assert "workspace_isolation" in runner_agent_text
    assert "start_new_session" in runner_agent_text
    assert "CREATE_NEW_PROCESS_GROUP" in runner_agent_text
    assert "os.killpg" in runner_agent_text
    assert "AI_EXECUTOR_APPROVAL_REQUIRED" in runner_agent_text
    assert "AI_EXECUTOR_COMMAND_NOT_ALLOWED" in runner_agent_text
    assert "HIGH_RISK_PATTERNS" in runner_agent_text
    assert "command_allowlist_enforced" in runner_agent_text
    assert "instruction_passed_via_stdin" in runner_agent_text
    assert "process_group_isolation" in runner_agent_text
    assert "server_high_risk_approval_required" in runner_agent_text
    assert "terminate_process_tree_on_timeout" in runner_agent_text
    assert "workspace_roots_enforced" in runner_agent_text
    assert "urllib.request.ProxyHandler({})" in runner_agent_text
    assert "_endpoint_is_loopback" in runner_agent_text
    assert "AI_BRAIN_BYPASS_PROXY" in runner_agent_text
    assert "subprocess.run(command_args" not in runner_agent_text
    assert "def _git_capture" in runner_agent_text
    assert "EXPECTED_HOST_OS=Linux" in install_text
    assert "This Runner package targets Linux/amd64" in install_text
    assert "VENV_DIR=\"${AI_BRAIN_RUNNER_VENV:-$SCRIPT_DIR/.venv}\"" in install_text
    assert "import cryptography" in install_text
    assert "pip install --disable-pip-version-check -r runner_requirements.txt" in install_text
    assert 'exec "${PYTHON:-python3}" runner_agent.py' in install_text
    assert "启动 Runner" in start_stop_text
    assert "停止 Runner" in start_stop_text
    assert "sudo systemctl start ai-brain-runner" in start_stop_text
    assert "sudo systemctl stop ai-brain-runner" in start_stop_text
    assert "sudo systemctl status ai-brain-runner" in start_stop_text
    assert f"AI_BRAIN_RUNNER_ID={runner_id}" in env_text
    assert (
        "AI_BRAIN_ENDPOINT=https://aibrain.example.com/api/system/ai-executor-runners" in env_text
    )
    assert "AI_BRAIN_RUNNER_TOKEN=<runner_token>" in env_text
    assert "AI_BRAIN_RUNNER_PACKAGE_VERSION=v1" in env_text
    assert "AI_BRAIN_POLL_INTERVAL_SECONDS=5" in env_text
    assert "AI_BRAIN_ASSESSMENT_GATEWAY_TIMEOUT_SECONDS=210" in env_text
    assert "AI_BRAIN_RUNNER_PRINT_BACKGROUND_LOGS=false" in env_text
    assert "AI_BRAIN_BYPASS_PROXY=auto" in env_text
    assert "NO_PROXY=127.0.0.1,localhost,::1" in env_text
    assert "AI_BRAIN_EXECUTORS=codex,claude,hermes,openclaw" in env_text
    assert "AI_BRAIN_WORKSPACE_ROOTS=/data/repos/e-ai-brain,/data/repos/service-a" in env_text
    assert config["executor_commands"]["codex"] == (
        "codex exec --disable code_mode_host --ephemeral"
    )
    assert config["package"] == {
        "arch": "amd64",
        "install_mode": "systemd",
        "target_os": "linux",
        "version": "v1",
    }
    assert config["runner"]["heartbeat_timeout_seconds"] == 180
    assert config["runner"]["max_concurrent_tasks"] == 2
    assert config["safety"]["command_allowlist_enforced"] is True
    assert config["safety"]["command_shell_disabled"] is True
    assert config["safety"]["cancel_check_interval_seconds"] == 2
    assert config["safety"]["cancel_process_tree_on_server_cancel"] is True
    assert "/Applications/Codex.app/Contents/Resources" in config["safety"]["extra_path_entries"]
    assert config["safety"]["instruction_passed_via_stdin"] is True
    assert config["safety"]["local_console_logs"] is False
    assert config["safety"]["print_background_logs"] is False
    assert config["safety"]["max_output_preview_chars"] == 4000
    assert config["safety"]["process_group_isolation"] is True
    assert config["safety"]["reject_unconfigured_executor"] is True
    assert config["safety"]["server_high_risk_approval_required"] is True
    assert config["safety"]["stream_logs"] is True
    assert config["safety"]["terminate_process_tree_on_timeout"] is True
    assert config["safety"]["workspace_roots_enforced"] is True
    assert manifest["package"]["target_os"] == "linux"
    assert manifest["package"]["arch"] == "amd64"
    assert manifest["package"]["install_mode"] == "systemd"
    assert manifest["package"]["version"] == "v1"
    assert "安装包版本: `v1`" in readme_text
    assert "Claude Code" in skill_text
    assert "AI Brain" in skill_text

    macos_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package"
        "?target_os=macos&arch=arm64&install_mode=launchd",
        headers=admin_headers,
    )
    assert macos_response.status_code == 200
    assert (
        f"ai-brain-runner-{runner_id}-macos-arm64-launchd.zip"
        in macos_response.headers["content-disposition"]
    )
    with zipfile.ZipFile(BytesIO(macos_response.content)) as archive:
        names = set(archive.namelist())
        assert "install.sh" in names
        assert "START_STOP.md" in names
        assert "launchd/com.ai-brain.runner.plist" in names
        assert "systemd/ai-brain-runner.service" not in names
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        install_text = archive.read("install.sh").decode("utf-8")
        start_stop_text = archive.read("START_STOP.md").decode("utf-8")
    assert manifest["package"]["target_os"] == "macos"
    assert manifest["package"]["arch"] == "arm64"
    assert manifest["package"]["install_mode"] == "launchd"
    assert "EXPECTED_HOST_OS=Darwin" in install_text
    assert "This Runner package targets macOS/arm64" in install_text
    assert "launchctl load" in start_stop_text
    assert "launchctl unload" in start_stop_text
    assert "launchctl list | grep ai-brain" in start_stop_text

    windows_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package"
        "?target_os=windows&arch=amd64&install_mode=service",
        headers=admin_headers,
    )
    assert windows_response.status_code == 200
    assert (
        f"ai-brain-runner-{runner_id}-windows-amd64-service.zip"
        in windows_response.headers["content-disposition"]
    )
    with zipfile.ZipFile(BytesIO(windows_response.content)) as archive:
        names = set(archive.namelist())
        assert "START_STOP.md" in names
        assert "install.ps1" in names
        assert "windows/ai-brain-runner-service.xml" in names
        assert "systemd/ai-brain-runner.service" not in names
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        start_stop_text = archive.read("START_STOP.md").decode("utf-8")
    assert manifest["package"]["target_os"] == "windows"
    assert manifest["package"]["arch"] == "amd64"
    assert manifest["package"]["install_mode"] == "service"
    assert "Start-Service ai-brain-runner" in start_stop_text
    assert "Stop-Service ai-brain-runner" in start_stop_text
    assert "Get-Service ai-brain-runner" in start_stop_text

    docker_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package"
        "?target_os=docker&arch=amd64&install_mode=docker",
        headers=admin_headers,
    )
    assert docker_response.status_code == 200
    with zipfile.ZipFile(BytesIO(docker_response.content)) as archive:
        names = set(archive.namelist())
        assert "START_STOP.md" in names
        assert "Dockerfile" in names
        assert "docker-compose.runner.yml" in names
        assert "runner_agent.py" in names
        assert "systemd/ai-brain-runner.service" not in names
        dockerfile_text = archive.read("Dockerfile").decode("utf-8")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        start_stop_text = archive.read("START_STOP.md").decode("utf-8")
    assert manifest["package"]["target_os"] == "docker"
    assert manifest["package"]["install_mode"] == "docker"
    assert "runner_agent.py" in dockerfile_text
    assert "docker compose -f docker-compose.runner.yml up -d --build" in start_stop_text
    assert "docker compose -f docker-compose.runner.yml down" in start_stop_text
    assert "docker compose -f docker-compose.runner.yml logs -f" in start_stop_text

    manual_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package"
        "?target_os=manual&arch=universal&install_mode=manual",
        headers=admin_headers,
    )
    assert manual_response.status_code == 200
    with zipfile.ZipFile(BytesIO(manual_response.content)) as archive:
        names = set(archive.namelist())
        assert "START_STOP.md" in names
        assert "runner_agent.py" in names
        assert "scripts/start-runner.sh" in names
        assert "scripts/start-runner.ps1" in names
        assert "systemd/ai-brain-runner.service" not in names
        assert "launchd/com.ai-brain.runner.plist" not in names
        assert "windows/ai-brain-runner-service.xml" not in names
        shell_text = archive.read("scripts/start-runner.sh").decode("utf-8")
        powershell_text = archive.read("scripts/start-runner.ps1").decode("utf-8")
        start_stop_text = archive.read("START_STOP.md").decode("utf-8")
    assert 'exec "${PYTHON:-python3}" runner_agent.py' in shell_text
    assert '& $python ".\\runner_agent.py"' in powershell_text
    assert "./scripts/start-runner.sh" in start_stop_text
    assert "Ctrl + C" in start_stop_text
    assert "./scripts/start-runner.ps1" in start_stop_text

    invalid_response = client.get(
        f"/api/system/ai-executor-runners/{runner_id}/install-package?target_os=solaris",
        headers=admin_headers,
    )
    assert invalid_response.status_code == 400
    assert invalid_response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_ai_executor_runner_agent_executes_configured_command_with_stdin(
    tmp_path,
    monkeypatch,
    capsys,
):
    app.state.store.reset()
    admin_headers = auth_headers()

    probe_script = tmp_path / "runner_probe.py"
    stdin_capture = tmp_path / "instruction.txt"
    probe_script.write_text(
        "\n".join(
            [
                "from pathlib import Path",
                "import sys",
                "instruction = sys.stdin.read()",
                "Path(sys.argv[1]).write_text(instruction, encoding='utf-8')",
                "print('runner-probe-started')",
                "print(instruction)",
            ],
        ),
        encoding="utf-8",
    )
    command = f'"{sys.executable}" "{probe_script}" "{stdin_capture}"'
    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "endpoint_url": "http://127.0.0.1:8000/api/system/ai-executor-runners",
            "executor_types": ["openclaw"],
            "metadata": {"executor_commands": {"openclaw": command}},
            "name": "本地 Runner 探针",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": [str(tmp_path)],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]
    package_response = client.get(
        f"/api/system/ai-executor-runners/{runner['id']}/install-package"
        "?target_os=manual&arch=universal&install_mode=manual",
        headers=admin_headers,
    )
    assert package_response.status_code == 200

    with zipfile.ZipFile(BytesIO(package_response.content)) as archive:
        runner_agent_text = archive.read("runner_agent.py").decode("utf-8")
        runner_config_text = archive.read("runner_config.json").decode("utf-8")

    config_path = tmp_path / "runner_config.json"
    config_path.write_text(runner_config_text, encoding="utf-8")
    monkeypatch.setenv("AI_BRAIN_RUNNER_ID", runner["id"])
    monkeypatch.setenv("AI_BRAIN_RUNNER_TOKEN", "runner-secret")
    monkeypatch.setenv(
        "AI_BRAIN_ENDPOINT",
        "http://127.0.0.1:8000/api/system/ai-executor-runners",
    )
    monkeypatch.setenv("AI_BRAIN_RUNNER_CONFIG", str(config_path))
    monkeypatch.setenv("AI_BRAIN_BYPASS_PROXY", "1")

    namespace: dict[str, object] = {"__name__": "ai_brain_runner_probe"}
    exec(compile(runner_agent_text, "runner_agent.py", "exec"), namespace)
    assert namespace["LOCAL_CONSOLE_LOGS"] is False
    monkeypatch.setenv("AI_BRAIN_RUNNER_PRINT_BACKGROUND_LOGS", "true")
    verbose_namespace: dict[str, object] = {"__name__": "ai_brain_runner_probe_verbose"}
    exec(compile(runner_agent_text, "runner_agent.py", "exec"), verbose_namespace)
    assert verbose_namespace["LOCAL_CONSOLE_LOGS"] is True
    monkeypatch.setenv("AI_BRAIN_RUNNER_PRINT_BACKGROUND_LOGS", "false")
    assert namespace["_parsed_json_output"]('```json\n{"summary": "ok"}\n```') == {
        "summary": "ok",
    }
    assert namespace["_executor_result_json"](
        duration_ms=10,
        executor_type="openclaw",
        exit_code=0,
        output_preview='{"summary": "ok"}',
        workspace_root=str(tmp_path),
    )["result"] == {"summary": "ok"}

    requests: list[dict[str, object]] = []

    def fake_request_json(
        method: str,
        url: str,
        payload: dict | None = None,
        *,
        timeout_seconds: int | None = None,
    ) -> dict:
        requests.append(
            {
                "method": method,
                "payload": payload or {},
                "timeout_seconds": timeout_seconds,
                "url": url,
            }
        )
        if url.endswith("/logs"):
            return {"data": {"task": {"status": payload.get("status") if payload else None}}}
        if url.endswith("/complete"):
            return {"data": {"task": {"status": payload.get("status") if payload else None}}}
        if "/runner-status" in url:
            return {"data": {"task": {"status": "running"}}}
        return {}

    namespace["_request_json"] = fake_request_json

    requests.clear()
    namespace["_run_task"](
        {
            "executor_type": "openclaw",
            "id": "runner_task_assessment_gateway",
            "instruction": "这个指令不应由本地执行器执行",
            "request_config": {"assessment_only": True},
            "task_kind": "assessment",
            "timeout_seconds": 5,
            "workspace_root": str(tmp_path),
        },
    )
    assessment_gateway_requests = [
        item
        for item in requests
        if str(item["url"]).endswith(
            "/ai-executor-tasks/runner_task_assessment_gateway/execute-assessment-gateway"
        )
    ]
    assert assessment_gateway_requests == [
        {
            "method": "POST",
            "payload": {"runner_id": runner["id"]},
            "timeout_seconds": 210,
            "url": (
                f"{namespace['API_ROOT']}/ai-executor-tasks/"
                "runner_task_assessment_gateway/execute-assessment-gateway"
            ),
        }
    ]
    assert not [item for item in requests if str(item["url"]).endswith("/complete")]

    instruction = "请扫描仓库质量并输出摘要"
    namespace["_run_task"](
        {
            "executor_type": "openclaw",
            "id": "runner_task_probe",
            "instruction": instruction,
            "request_config": {},
            "timeout_seconds": 5,
            "workspace_root": str(tmp_path),
        },
    )

    captured = capsys.readouterr()
    assert "runner_task_probe" not in captured.out
    assert "runner_task_probe" not in captured.err
    assert stdin_capture.read_text(encoding="utf-8") == instruction
    log_requests = [item for item in requests if str(item["url"]).endswith("/logs")]
    assert log_requests[0]["payload"]["logs"][0]["message"].startswith("Starting openclaw")
    assert any(
        log["message"] == "runner-probe-started"
        for request in log_requests
        for log in request["payload"]["logs"]
    )
    complete_requests = [item for item in requests if str(item["url"]).endswith("/complete")]
    assert len(complete_requests) == 1
    complete_payload = complete_requests[0]["payload"]
    assert complete_payload["runner_id"] == runner["id"]
    assert complete_payload["status"] == "succeeded"
    assert complete_payload["error_code"] is None
    assert complete_payload["result_json"]["command_shell"] is False
    assert complete_payload["result_json"]["exit_code"] == 0
    assert "runner-probe-started" in complete_payload["result_json"]["output_preview"]
    assert complete_payload["result_json"]["workspace_root"] == str(tmp_path)
    proof = complete_payload["result_json"]["execution_attestation"]
    unsigned_result = {
        key: value
        for key, value in complete_payload["result_json"].items()
        if key != "execution_attestation"
    }
    assert proof["payload"] == {
        "result_sha256": hashlib.sha256(
            namespace["_canonical_attestation_payload"](unsigned_result)
        ).hexdigest(),
        "runner_task_id": "runner_task_probe",
        "status": "succeeded",
    }
    Ed25519PublicKey.from_public_bytes(
        base64.b64decode(namespace["_attestation_public_key"]()),
    ).verify(
        base64.b64decode(proof["signature"]),
        namespace["_canonical_attestation_payload"](proof["payload"]),
    )
    namespace["LOCAL_CONSOLE_LOGS"] = True
    namespace["_print_local_log"]("runner_task_probe", {"level": "info", "message": "visible"})
    captured = capsys.readouterr()
    assert "visible" in captured.out

    fake_home = tmp_path / "runner_home"
    fake_codex_bin = fake_home / ".local" / "bin"
    fake_codex_bin.mkdir(parents=True)
    fake_codex = fake_codex_bin / "codex"
    fake_codex.write_text("#!/usr/bin/env sh\necho codex-from-user-bin\n", encoding="utf-8")
    fake_codex.chmod(0o755)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("PATH", "")
    namespace["EXECUTOR_COMMANDS"] = {"codex": "codex", "openclaw": command}

    _command, command_args, command_error = namespace["_resolve_executor_command"]("codex")

    assert command_error is None
    assert command_args[0] == str(fake_codex)
    assert command_args[1:] == ["exec", "--disable", "code_mode_host", "--ephemeral"]

    namespace["EXECUTOR_COMMANDS"] = {
        "codex": f'"{fake_codex}" exec',
        "openclaw": command,
    }
    _command, command_args, command_error = namespace["_resolve_executor_command"]("codex")

    assert command_error is None
    assert command_args == [
        str(fake_codex),
        "exec",
        "--disable",
        "code_mode_host",
        "--ephemeral",
    ]

    namespace["WORKSPACE_ROOTS"] = [str(tmp_path)]
    worktree_path = tmp_path.parent / ".ai-brain-worktrees" / tmp_path.name / "runner-task"
    assert namespace["_workspace_allowed"](str(worktree_path)) is True
    assert namespace["_workspace_allowed"](str(tmp_path.parent / "unrelated-repository")) is False

    stdin_capture.write_text("previous instruction", encoding="utf-8")
    requests.clear()
    namespace["_run_task"](
        {
            "executor_type": "openclaw",
            "id": "runner_task_high_risk_blocked",
            "instruction": "git push origin main",
            "request_config": {},
            "timeout_seconds": 5,
            "workspace_root": str(tmp_path),
        },
    )
    assert stdin_capture.read_text(encoding="utf-8") == "previous instruction"
    blocked_complete_requests = [
        item for item in requests if str(item["url"]).endswith("/complete")
    ]
    assert len(blocked_complete_requests) == 1
    blocked_payload = blocked_complete_requests[0]["payload"]
    assert blocked_payload["status"] == "failed"
    assert blocked_payload["error_code"] == "AI_EXECUTOR_APPROVAL_REQUIRED"
    assert blocked_payload["result_json"]["blocked_operations"] == ["git_push_or_merge"]

    requests.clear()
    namespace["_run_task"](
        {
            "executor_type": "openclaw",
            "id": "runner_task_high_risk_approved",
            "instruction": "git push origin main",
            "request_config": {
                "ai_executor_safety": {
                    "approval": {"approval_id": "runner_approval_001"},
                    "status": "approved",
                },
            },
            "timeout_seconds": 5,
            "workspace_root": str(tmp_path),
        },
    )
    assert stdin_capture.read_text(encoding="utf-8") == "git push origin main"
    approved_complete_requests = [
        item for item in requests if str(item["url"]).endswith("/complete")
    ]
    assert len(approved_complete_requests) == 1
    approved_payload = approved_complete_requests[0]["payload"]
    assert approved_payload["status"] == "succeeded"
    assert approved_payload["error_code"] is None


def test_ai_executor_runner_grants_codex_linked_worktree_git_metadata_access(
    tmp_path,
    monkeypatch,
):
    """A Codex task in a linked worktree must be able to create Git metadata locks."""
    app.state.store.reset()
    admin_headers = auth_headers()
    primary_repository = tmp_path / "primary-repository"
    primary_repository.mkdir()
    subprocess.run(
        ["git", "init", str(primary_repository)], check=True, capture_output=True, text=True
    )
    subprocess.run(
        ["git", "-C", str(primary_repository), "config", "user.email", "runner@example.com"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(primary_repository), "config", "user.name", "Runner Test"],
        check=True,
        capture_output=True,
        text=True,
    )
    (primary_repository / "README.md").write_text("runner fixture\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(primary_repository), "add", "README.md"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(primary_repository), "commit", "-m", "runner fixture"],
        check=True,
        capture_output=True,
        text=True,
    )
    repository = tmp_path / "repository"
    subprocess.run(
        ["git", "-C", str(primary_repository), "worktree", "add", str(repository)],
        check=True,
        capture_output=True,
        text=True,
    )

    captured_args = tmp_path / "codex-args.json"
    fake_codex = tmp_path / "codex"
    fake_codex.write_text(
        "\n".join(
            [
                "#!/usr/bin/env python3",
                "import json",
                "import os",
                "import sys",
                "from pathlib import Path",
                "Path(os.environ['AI_BRAIN_TEST_CODEX_ARGS']).write_text(",
                "    json.dumps(sys.argv[1:]), encoding='utf-8'",
                ")",
                "print('codex-args-captured')",
            ],
        ),
        encoding="utf-8",
    )
    fake_codex.chmod(0o755)
    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "endpoint_url": "http://127.0.0.1:8000/api/system/ai-executor-runners",
            "executor_types": ["codex"],
            "metadata": {"executor_commands": {"codex": f'"{fake_codex}" exec'}},
            "name": "Codex worktree metadata runner",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": [str(repository)],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]
    package_response = client.get(
        f"/api/system/ai-executor-runners/{runner['id']}/install-package"
        "?target_os=manual&arch=universal&install_mode=manual",
        headers=admin_headers,
    )
    assert package_response.status_code == 200
    with zipfile.ZipFile(BytesIO(package_response.content)) as archive:
        runner_agent_text = archive.read("runner_agent.py").decode("utf-8")
        runner_config_text = archive.read("runner_config.json").decode("utf-8")

    config_path = tmp_path / "runner_config.json"
    config_path.write_text(runner_config_text, encoding="utf-8")
    monkeypatch.setenv("AI_BRAIN_RUNNER_ID", runner["id"])
    monkeypatch.setenv("AI_BRAIN_RUNNER_TOKEN", "runner-secret")
    monkeypatch.setenv(
        "AI_BRAIN_ENDPOINT",
        "http://127.0.0.1:8000/api/system/ai-executor-runners",
    )
    monkeypatch.setenv("AI_BRAIN_RUNNER_CONFIG", str(config_path))
    monkeypatch.setenv("AI_BRAIN_BYPASS_PROXY", "1")
    monkeypatch.setenv("AI_BRAIN_TEST_CODEX_ARGS", str(captured_args))
    namespace: dict[str, object] = {"__name__": "ai_brain_codex_worktree_runner"}
    exec(compile(runner_agent_text, "runner_agent.py", "exec"), namespace)

    complete_payloads: list[dict] = []

    def fake_request_json(
        method: str,
        url: str,
        payload: dict | None = None,
        *,
        timeout_seconds: int | None = None,
    ) -> dict:
        if url.endswith("/complete"):
            complete_payloads.append(payload or {})
        return {"data": {"task": {"status": "running"}}}

    namespace["_request_json"] = fake_request_json
    namespace["_run_task"](
        {
            "executor_type": "codex",
            "id": "runner_task_codex_git_metadata",
            "instruction": "create a commit for this isolated worktree",
            "request_config": {},
            "timeout_seconds": 5,
            "workspace_root": str(repository),
        },
    )

    assert len(complete_payloads) == 1
    result_json = complete_payloads[0]["result_json"]
    isolation = result_json["workspace_isolation"]
    worktree_path = isolation["worktree_path"]
    worktree_git_file = (
        tmp_path
        / ".ai-brain-worktrees"
        / repository.name
        / "runner_task_codex_git_metadata"
        / ".git"
    )
    gitdir_line = worktree_git_file.read_text(encoding="utf-8")
    worktree_git_dir = gitdir_line.removeprefix("gitdir: ").strip()
    common_git_dir = str(primary_repository / ".git")
    try:
        args = json.loads(captured_args.read_text(encoding="utf-8"))
        add_dirs = [
            args[index + 1]
            for index, value in enumerate(args[:-1])
            if value == "--add-dir"
        ]

        assert result_json["execution_workspace_root"] == worktree_path
        assert add_dirs == [worktree_git_dir, common_git_dir]
    finally:
        namespace["_discard_isolated_workspace"](isolation)


def test_ai_executor_runner_verifies_frozen_file_contains_acceptance_case(
    tmp_path,
    monkeypatch,
):
    """The independent Runner must emit evidence for frozen acceptance checks."""
    app.state.store.reset()
    admin_headers = auth_headers()
    repository = tmp_path / "repository"
    artifact = repository / "docs" / "e2e" / "delivery.md"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("delivery\nACCEPTANCE-MARKER\n", encoding="utf-8")
    subprocess.run(["git", "init", str(repository)], check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "runner@example.com"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.name", "Runner Test"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "add", "docs/e2e/delivery.md"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "commit", "-m", "acceptance fixture"],
        check=True,
        capture_output=True,
        text=True,
    )
    created_runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "endpoint_url": "http://127.0.0.1:8000/api/system/ai-executor-runners",
            "executor_types": ["codex"],
            "name": "Acceptance verification runner",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": [str(repository)],
        },
        headers=admin_headers,
    )
    assert created_runner.status_code == 200
    runner = created_runner.json()["data"]
    package_response = client.get(
        f"/api/system/ai-executor-runners/{runner['id']}/install-package"
        "?target_os=manual&arch=universal&install_mode=manual",
        headers=admin_headers,
    )
    assert package_response.status_code == 200
    with zipfile.ZipFile(BytesIO(package_response.content)) as archive:
        runner_agent_text = archive.read("runner_agent.py").decode("utf-8")
        runner_config_text = archive.read("runner_config.json").decode("utf-8")

    config_path = tmp_path / "runner_config.json"
    config_path.write_text(runner_config_text, encoding="utf-8")
    monkeypatch.setenv("AI_BRAIN_RUNNER_ID", runner["id"])
    monkeypatch.setenv("AI_BRAIN_RUNNER_TOKEN", "runner-secret")
    monkeypatch.setenv(
        "AI_BRAIN_ENDPOINT",
        "http://127.0.0.1:8000/api/system/ai-executor-runners",
    )
    monkeypatch.setenv("AI_BRAIN_RUNNER_CONFIG", str(config_path))
    monkeypatch.setenv("AI_BRAIN_BYPASS_PROXY", "1")
    namespace: dict[str, object] = {"__name__": "ai_brain_acceptance_quality_runner"}
    exec(compile(runner_agent_text, "runner_agent.py", "exec"), namespace)

    completed: list[dict] = []

    def fake_request_json(
        method: str,
        url: str,
        payload: dict | None = None,
        *,
        timeout_seconds: int | None = None,
    ) -> dict:
        if url.endswith("/complete"):
            completed.append(payload or {})
        return {"data": {"task": {"status": "running"}}}

    namespace["_request_json"] = fake_request_json
    namespace["_run_quality_gate_task"](
        {
            "id": "runner_task_quality_acceptance",
            "input_payload": {
                "acceptance_cases": [
                    {
                        "case_id": "acceptance_case_001",
                        "verification": {
                            "path": "docs/e2e/delivery.md",
                            "required_text": ["ACCEPTANCE-MARKER"],
                            "type": "file_contains",
                        },
                    }
                ],
                "checks": [{"catalog_code": "", "required": True, "type": "secret_scan"}],
            },
            "timeout_seconds": 5,
            "workspace_root": str(repository),
        }
    )

    assert len(completed) == 1
    assert completed[0]["status"] == "succeeded"
    acceptance_results = completed[0]["result_json"]["acceptance_results"]
    assert acceptance_results[0]["case_id"] == "acceptance_case_001"
    assert acceptance_results[0]["status"] == "passed"
    assert acceptance_results[0]["artifact_ref"].startswith(
        f"runner://{runner['id']}/runner_task_quality_acceptance/acceptance:"
    )
    assert acceptance_results[0]["commit_sha"]

    artifact.write_text("delivery\nUNCOMMITTED-MARKER\n", encoding="utf-8")
    namespace["_run_quality_gate_task"](
        {
            "id": "runner_task_quality_uncommitted_acceptance",
            "input_payload": {
                "acceptance_cases": [
                    {
                        "case_id": "acceptance_case_002",
                        "verification": {
                            "path": "docs/e2e/delivery.md",
                            "required_text": ["UNCOMMITTED-MARKER"],
                            "type": "file_contains",
                        },
                    }
                ],
                "checks": [{"catalog_code": "", "required": True, "type": "secret_scan"}],
            },
            "timeout_seconds": 5,
            "workspace_root": str(repository),
        }
    )

    uncommitted_results = completed[1]["result_json"]["acceptance_results"]
    assert uncommitted_results[0]["status"] == "failed"
    assert uncommitted_results[0]["commit_sha"] == acceptance_results[0]["commit_sha"]


def test_acceptance_case_validation_returns_a_client_error() -> None:
    app.state.store.reset()
    app.state.store.products["product_acceptance"] = {"id": "product_acceptance"}
    app.state.store.requirements["requirement_acceptance"] = {
        "id": "requirement_acceptance",
        "product_id": "product_acceptance",
    }
    headers = auth_headers()
    plan_response = client.post(
        "/api/requirements/requirement_acceptance/acceptance-test-plans",
        json={"product_id": "product_acceptance", "title": "验收计划"},
        headers=headers,
    )
    assert plan_response.status_code == 200
    plan_id = plan_response.json()["data"]["id"]

    invalid = client.post(
        f"/api/acceptance-test-plans/{plan_id}/cases",
        json={
            "case_code": "acceptance.invalid_path",
            "criterion": "验证文件路径",
            "title": "非法文件路径",
            "verification": {
                "path": "../outside.txt",
                "required_text": ["marker"],
                "type": "file_contains",
            },
        },
        headers=headers,
    )

    assert invalid.status_code == 400
    assert invalid.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_ai_executor_runner_token_rotation_logs_cancel_and_timeout_controls():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "heartbeat_timeout_seconds": 30,
            "name": "OpenClaw Runner",
            "protocol": "runner_polling",
            "runner_token": "runner-secret-v1",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]

    rotated = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/rotate-token",
        json={"runner_token": "runner-secret-v2"},
        headers=admin_headers,
    )
    assert rotated.status_code == 200
    rotated_runner = rotated.json()["data"]
    assert rotated_runner["runner_token"] == "runner-secret-v2"
    assert rotated_runner["token_rotated_at"]
    assert rotated_runner["token_version"] == 2

    old_heartbeat = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {}},
        headers={"X-Runner-Token": "runner-secret-v1"},
    )
    assert old_heartbeat.status_code == 401

    new_heartbeat = client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {"pid": 123}},
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert new_heartbeat.status_code == 200

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "environment": "dev",
            "name": "OpenClaw Runner 连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "instruction_timeout_seconds": 1,
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_cancel_timeout",
            "connection_id": connection["id"],
            "name": "OpenClaw 取消超时",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "执行较长仓库扫描并持续输出日志。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual"}},
        headers=admin_headers,
    ).json()["data"]
    task_id = invoked["response_summary"]["json"]["runner_task_id"]

    claimed = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert claimed.status_code == 200

    appended_logs = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/logs",
        json={
            "logs": [
                {"level": "info", "message": "checkout repository"},
                {"level": "info", "message": "scan started"},
            ],
            "runner_id": runner["id"],
            "status": "running",
        },
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert appended_logs.status_code == 200
    assert appended_logs.json()["data"]["task"]["status"] == "running"

    logs = client.get(
        f"/api/system/ai-executor-tasks/{task_id}/logs",
        headers=admin_headers,
    )
    assert logs.status_code == 200
    assert [entry["sequence"] for entry in logs.json()["data"]["logs"]] == [1, 2]
    assert logs.json()["data"]["logs"][1]["message"] == "scan started"

    cancelled = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/cancel",
        json={"reason": "用户手动停止"},
        headers=admin_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["data"]["task"]["status"] == "cancel_requested"
    assert cancelled.json()["data"]["task"]["error_code"] == "AI_EXECUTOR_TASK_CANCEL_REQUESTED"

    runner_status = client.get(
        f"/api/system/ai-executor-tasks/{task_id}/runner-status?runner_id={runner['id']}",
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert runner_status.status_code == 200
    assert runner_status.json()["data"]["task"]["status"] == "cancel_requested"
    assert runner_status.json()["data"]["task"]["error_code"] == "AI_EXECUTOR_TASK_CANCEL_REQUESTED"

    confirmed_cancel = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/complete",
        json={
            "error_code": "AI_EXECUTOR_TASK_CANCELLED",
            "error_message": "用户手动停止",
            "runner_id": runner["id"],
            "status": "cancelled",
        },
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert confirmed_cancel.status_code == 200
    assert confirmed_cancel.json()["data"]["task"]["status"] == "cancelled"

    late_complete = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/complete",
        json={
            "logs": [{"level": "info", "message": "late success"}],
            "result_json": {"ok": True},
            "runner_id": runner["id"],
            "status": "succeeded",
        },
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert late_complete.status_code == 409
    assert late_complete.json()["detail"]["code"] == "AI_EXECUTOR_TASK_TERMINAL"

    retried = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/retry",
        json={"reason": "修复 Runner 后重试"},
        headers=admin_headers,
    )
    assert retried.status_code == 200
    retried_task = retried.json()["data"]["task"]
    assert retried.json()["data"]["source_task"]["id"] == task_id
    assert retried_task["id"] != task_id
    assert retried_task["status"] == "queued"
    assert retried_task["request_config"]["retry_of_task_id"] == task_id
    assert retried_task["request_config"]["retry_history"][-1]["source_status"] == "cancelled"
    assert retried_task["logs"][0]["message"].startswith(f"Task retried from {task_id}")

    retry_claim = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert retry_claim.status_code == 200
    assert retry_claim.json()["data"]["task"]["id"] == retried_task["id"]

    retry_complete = client.post(
        f"/api/system/ai-executor-tasks/{retried_task['id']}/complete",
        json={
            "logs": [{"level": "info", "message": "retry succeeded"}],
            "result_json": {"ok": True},
            "runner_id": runner["id"],
            "status": "succeeded",
        },
        headers={"X-Runner-Token": "runner-secret-v2"},
    )
    assert retry_complete.status_code == 200

    retry_succeeded_again = client.post(
        f"/api/system/ai-executor-tasks/{retried_task['id']}/retry",
        json={"reason": "重复重试"},
        headers=admin_headers,
    )
    assert retry_succeeded_again.status_code == 409
    assert retry_succeeded_again.json()["detail"]["code"] == "AI_EXECUTOR_TASK_NOT_RETRYABLE"

    retry_audit = client.get(
        f"/api/audit/events?event_type=ai_executor_task.retry_requested"
        f"&subject_id={retried_task['id']}",
        headers=admin_headers,
    ).json()["data"]["items"]
    assert retry_audit[0]["payload"]["source_task_id"] == task_id

    timed_out_task = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "manual-timeout"}},
        headers=admin_headers,
    ).json()["data"]
    timed_out_task_id = timed_out_task["response_summary"]["json"]["runner_task_id"]
    scanned = client.post(
        "/api/system/ai-executor-tasks/timeout-scan",
        json={"now": "2099-01-01T00:00:00+00:00"},
        headers=admin_headers,
    )
    assert scanned.status_code == 200
    assert timed_out_task_id in scanned.json()["data"]["timed_out_task_ids"]

    timeout_logs = client.get(
        f"/api/system/ai-executor-tasks/{timed_out_task_id}/logs",
        headers=admin_headers,
    ).json()["data"]
    assert timeout_logs["task"]["status"] == "timed_out"
    assert timeout_logs["task"]["error_code"] == "AI_EXECUTOR_TASK_TIMEOUT"


def test_ai_executor_task_lease_requeue_and_dead_letter_controls():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "heartbeat_timeout_seconds": 30,
            "name": "OpenClaw Lease Runner",
            "protocol": "runner_polling",
            "runner_token": "runner-lease-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    client.post(
        f"/api/system/ai-executor-runners/{runner['id']}/heartbeat",
        json={"metadata": {"pid": 456}},
        headers={"X-Runner-Token": "runner-lease-secret"},
    )

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "environment": "dev",
            "name": "OpenClaw Lease Runner 连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "instruction_timeout_seconds": 3600,
                    "lease_timeout_seconds": 1,
                    "max_reclaim_count": 1,
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_lease_recovery",
            "connection_id": connection["id"],
            "name": "OpenClaw 租约恢复",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "执行仓库扫描并通过租约检测异常中断。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    invoked = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"input_payload": {"source": "lease-test"}},
        headers=admin_headers,
    ).json()["data"]
    task_id = invoked["response_summary"]["json"]["runner_task_id"]

    first_claim = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-lease-secret"},
    )
    assert first_claim.status_code == 200
    first_claim_task = first_claim.json()["data"]["task"]
    assert first_claim_task["id"] == task_id
    assert first_claim_task["request_config"]["reliability"]["lease_timeout_seconds"] == 1

    requeue_scan = client.post(
        "/api/system/ai-executor-tasks/timeout-scan",
        json={"now": "2099-01-01T00:00:00+00:00"},
        headers=admin_headers,
    )
    assert requeue_scan.status_code == 200
    requeue_data = requeue_scan.json()["data"]
    assert task_id in requeue_data["requeued_task_ids"]
    assert task_id not in requeue_data["timed_out_task_ids"]
    assert requeue_data["summary"] == {
        "dead_letter_count": 0,
        "manual_attention_required": False,
        "message": "已将租约过期任务重派回队列，等待 Runner 重新认领。",
        "requeued_count": 1,
        "scanned_at": "2099-01-01T00:00:00+00:00",
        "status": "requeued",
        "timed_out_count": 0,
        "total_affected": 1,
    }
    assert requeue_data["next_actions"] == [
        {
            "description": "重派任务已回到 queued，在线 Runner 会在后续轮询中重新认领。",
            "key": "watch_requeued_tasks",
            "label": "等待 Runner 重新认领",
            "severity": "info",
            "task_ids": [task_id],
        },
    ]
    requeued_task = next(task for task in requeue_data["tasks"] if task["id"] == task_id)
    assert requeued_task["status"] == "queued"
    assert requeued_task["claimed_at"] is None
    assert requeued_task["request_config"]["reliability"]["reclaim_count"] == 1

    second_claim = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-lease-secret"},
    )
    assert second_claim.status_code == 200
    assert second_claim.json()["data"]["task"]["id"] == task_id

    dead_letter_scan = client.post(
        "/api/system/ai-executor-tasks/timeout-scan",
        json={"now": "2099-01-01T00:00:00+00:00"},
        headers=admin_headers,
    )
    assert dead_letter_scan.status_code == 200
    dead_letter_data = dead_letter_scan.json()["data"]
    assert task_id in dead_letter_data["dead_letter_task_ids"]
    assert dead_letter_data["summary"] == {
        "dead_letter_count": 1,
        "manual_attention_required": True,
        "message": "发现需要人工处理的 Runner 任务，请查看死信或超时任务日志。",
        "requeued_count": 0,
        "scanned_at": "2099-01-01T00:00:00+00:00",
        "status": "attention_required",
        "timed_out_count": 0,
        "total_affected": 1,
    }
    assert dead_letter_data["next_actions"] == [
        {
            "description": "死信任务已超过最大重派次数，需要查看日志、修复 Runner 或手动重试。",
            "key": "inspect_dead_letter_tasks",
            "label": "查看死信任务日志",
            "severity": "error",
            "task_ids": [task_id],
        },
    ]
    dead_letter_task = next(task for task in dead_letter_data["tasks"] if task["id"] == task_id)
    assert dead_letter_task["status"] == "dead_letter"
    assert dead_letter_task["error_code"] == "AI_EXECUTOR_TASK_LEASE_EXPIRED"

    listed = client.get(
        "/api/system/ai-executor-tasks?status=dead_letter&page=1&page_size=10",
        headers=admin_headers,
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]["items"]] == [task_id]

    logs = client.get(
        f"/api/system/ai-executor-tasks/{task_id}/logs",
        headers=admin_headers,
    ).json()["data"]["logs"]
    assert [entry["level"] for entry in logs] == ["warning", "error"]


def test_scheduled_ai_executor_runner_completion_updates_run_detail():
    app.state.store.reset()
    admin_headers = auth_headers()
    client.get("/api/system/plugin-marketplace", headers=admin_headers)

    runner = client.post(
        "/api/system/ai-executor-runners",
        json={
            "executor_types": ["openclaw"],
            "name": "OpenClaw 本地执行器",
            "protocol": "runner_polling",
            "runner_token": "runner-secret",
            "workspace_roots": ["/Users/zeek/source/e-ai-brain"],
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "runner://ai-executor",
            "environment": "dev",
            "name": "OpenClaw Runner 连接",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "query": {
                    "executor_type": "openclaw",
                    "runner_id": runner["id"],
                    "workspace_root": "/Users/zeek/source/e-ai-brain",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "openclaw_code_scan",
            "connection_id": connection["id"],
            "name": "OpenClaw 代码扫描",
            "plugin_id": "plugin_standard_ai_executor",
            "request_config": {
                "instruction": "定期扫描仓库质量、安全和规范问题，输出 JSON。",
                "tool_name": "ai_executor.run_instruction",
            },
            "result_mapping": {"write_target": "scheduled_job_result"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    job = client.post(
        "/api/system/scheduled-jobs",
        json={
            "enabled": True,
            "execution_mode": "deterministic",
            "job_type": "plugin_action_invoke",
            "name": "OpenClaw 定时巡检",
            "plugin_action_id": action["id"],
            "plugin_connection_id": connection["id"],
            "schedule_type": "manual",
            "source_system": "ai_executor",
        },
        headers=admin_headers,
    ).json()["data"]

    run_response = client.post(
        f"/api/system/scheduled-jobs/{job['id']}/run",
        headers=admin_headers,
    )
    assert run_response.status_code == 200
    run = run_response.json()["data"]
    assert run["status"] == "running"
    assert run["finished_at"] is None
    runner_node = run["result_summary"]["execution_nodes"]["runner_execution"]
    assert runner_node["executor_type"] == "openclaw"
    assert runner_node["status"] == "queued"
    assert run["result_summary"]["execution_nodes"]["result_action"]["status"] == "waiting_runner"
    task_id = runner_node["runner_task_id"]

    claimed = client.post(
        "/api/system/ai-executor-tasks/claim",
        json={"executor_type": "openclaw", "runner_id": runner["id"]},
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["data"]["task"]["id"] == task_id

    completed = client.post(
        f"/api/system/ai-executor-tasks/{task_id}/complete",
        json={
            "logs": [{"level": "info", "message": "openclaw scan finished"}],
            "result_json": {
                "finding_count": 2,
                "records_imported": 2,
                "summary": "发现 2 个中风险规范问题",
            },
            "runner_id": runner["id"],
            "status": "succeeded",
        },
        headers={"X-Runner-Token": "runner-secret"},
    )
    assert completed.status_code == 200

    runs = client.get(
        f"/api/system/scheduled-job-runs?scheduled_job_id={job['id']}",
        headers=admin_headers,
    ).json()["data"]
    completed_run = runs["items"][0]
    assert completed_run["id"] == run["id"]
    assert completed_run["status"] == "succeeded"
    assert completed_run["records_imported"] == 2
    completed_runner_node = completed_run["result_summary"]["execution_nodes"]["runner_execution"]
    assert completed_runner_node["status"] == "succeeded"
    assert completed_runner_node["result_json"]["summary"] == "发现 2 个中风险规范问题"
    result_action = completed_run["result_summary"]["execution_nodes"]["result_action"]
    assert result_action["status"] == "succeeded"
    assert result_action["feedback"]["runner_result"]["finding_count"] == 2


def test_result_write_targets_registry_drives_action_mapping_forms():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.get(
        "/api/system/result-write-targets",
        headers=admin_headers,
    )

    assert response.status_code == 200
    items = response.json()["data"]["items"]
    by_code = {item["code"]: item for item in items}
    assert set(by_code) >= {
        "bugs",
        "code_inspection_reports",
        "dingtalk_aitable_records",
        "dingtalk_document",
        "email_notifications",
        "requirements",
        "scheduled_job_result",
        "user_feedback_insights",
    }
    bugs = by_code["bugs"]
    assert bugs["label"] == "Bug 管理"
    assert bugs["default_result_mapping"] == {
        "bugs_path": "$.bugs",
        "write_target": "bugs",
    }
    assert bugs["mapping_fields"][0]["key"] == "bugs_path"
    user_insights = by_code["user_feedback_insights"]
    assert user_insights["default_result_mapping"] == {
        "insights_path": "$.insights",
        "records_imported_path": "$.row_count",
        "rows_path": "$.rows",
        "write_target": "user_feedback_insights",
    }
    assert user_insights["mapping_fields"] == []
    code_inspection = by_code["code_inspection_reports"]
    assert code_inspection["label"] == "代码巡检报告"
    assert code_inspection["form_label"] == "代码巡检报告"
    assert code_inspection["default_result_mapping"] == {
        "branch_path": "$.branch",
        "commit_sha_path": "$.commit_sha",
        "findings_path": "$.findings",
        "repository_id_path": "$.repository_id",
        "risk_level_path": "$.risk_level",
        "summary_path": "$.summary",
        "write_target": "code_inspection_reports",
    }
    assert code_inspection["mapping_fields"][0] == {
        "description": "代码问题列表所在路径。",
        "key": "findings_path",
        "label": "Finding 列表 JSONPath",
        "placeholder": "$.findings",
        "required": True,
    }
    email = by_code["email_notifications"]
    assert email["default_result_mapping"]["recipients_path"] == "$.recipients"
    assert email["mapping_fields"][0]["required"] is True
    dingtalk_document = by_code["dingtalk_document"]
    assert dingtalk_document["label"] == "钉钉文档"
    assert dingtalk_document["default_result_mapping"] == {
        "content_template": "{{result_summary}}",
        "document_id": "",
        "document_id_path": "$.document_id",
        "status_path": "$.status",
        "write_mode": "append",
        "write_target": "dingtalk_document",
    }
    assert dingtalk_document["mapping_fields"][0]["label"] == "钉钉文档链接或 ID"
    assert dingtalk_document["mapping_fields"][0]["placeholder"] == (
        "https://alidocs.dingtalk.com/i/nodes/..."
    )
    assert dingtalk_document["mapping_fields"][1]["type"] == "textarea"
    assert dingtalk_document["mapping_fields"][2]["type"] == "select"
    assert dingtalk_document["mapping_fields"][2]["options"] == [
        {"label": "追加内容", "value": "append"},
        {"label": "覆盖内容", "value": "overwrite"},
    ]
    dingtalk_aitable = by_code["dingtalk_aitable_records"]
    assert dingtalk_aitable["label"] == "钉钉表格"
    assert dingtalk_aitable["default_result_mapping"] == {
        "records_path": "$.records",
        "records_template": "{{result_json}}",
        "record_id_path": "$.result.recordIds",
        "status_path": "$.success",
        "table_id": "",
        "write_target": "dingtalk_aitable_records",
    }
    assert dingtalk_aitable["mapping_fields"][0]["label"] == "数据表 Table ID"
    assert dingtalk_aitable["mapping_fields"][1]["type"] == "textarea"
    requirements = by_code["requirements"]
    assert requirements["label"] == "需求管理"
    assert requirements["default_result_mapping"] == {
        "priority": "P1",
        "requirements_path": "$.requirements",
        "source": "user_feedback",
        "write_target": "requirements",
    }
    assert requirements["mapping_fields"][0]["label"] == "需求列表 JSONPath"
    assert requirements["mapping_fields"][1]["type"] == "select"


def test_plugin_resources_delete_requires_unused_dependencies():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, action = create_plugin_bundle(admin_headers)

    blocked_plugin_delete = client.delete(
        f"/api/system/plugins/{plugin['id']}",
        headers=admin_headers,
    )
    assert blocked_plugin_delete.status_code == 409
    assert "正在被使用" in blocked_plugin_delete.text
    assert "连接" in blocked_plugin_delete.text
    assert "动作" in blocked_plugin_delete.text

    deleted_connection = client.delete(
        f"/api/system/plugin-connections/{connection['id']}",
        headers=admin_headers,
    )
    assert deleted_connection.status_code == 200
    assert deleted_connection.json()["data"] == {"deleted": True, "id": connection["id"]}
    assert app.state.store.plugin_actions[action["id"]]["connection_id"] is None

    deleted_action = client.delete(
        f"/api/system/plugin-actions/{action['id']}",
        headers=admin_headers,
    )
    assert deleted_action.status_code == 200
    assert deleted_action.json()["data"] == {"deleted": True, "id": action["id"]}

    deleted_plugin = client.delete(
        f"/api/system/plugins/{plugin['id']}",
        headers=admin_headers,
    )
    assert deleted_plugin.status_code == 200
    assert deleted_plugin.json()["data"] == {"deleted": True, "id": plugin["id"]}

    audit_events = client.get("/api/audit/events", headers=admin_headers).json()["data"]["items"]
    event_types = [event["event_type"] for event in audit_events]
    assert "plugin_action.deleted" in event_types
    assert "plugin_connection.deleted" in event_types
    assert "plugin.deleted" in event_types


def test_plugin_resource_delete_preserves_historical_invocation_logs():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, action = create_plugin_bundle(admin_headers)

    invoke_response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        headers=admin_headers,
        json={"connection_id": connection["id"], "input_payload": {"timezone": "Asia/Shanghai"}},
    )
    assert invoke_response.status_code == 200
    invocation_log = invoke_response.json()["data"]

    deleted_connection = client.delete(
        f"/api/system/plugin-connections/{connection['id']}",
        headers=admin_headers,
    )
    assert deleted_connection.status_code == 200
    stored_action = app.state.store.plugin_actions[action["id"]]
    stored_log = app.state.store.plugin_invocation_logs[invocation_log["id"]]
    assert stored_action["connection_id"] is None
    assert stored_log["connection_id"] is None
    assert stored_log["action_id"] == action["id"]
    assert stored_log["plugin_id"] == plugin["id"]

    deleted_action = client.delete(
        f"/api/system/plugin-actions/{action['id']}",
        headers=admin_headers,
    )
    assert deleted_action.status_code == 200
    stored_log = app.state.store.plugin_invocation_logs[invocation_log["id"]]
    assert stored_log["action_id"] is None
    assert stored_log["plugin_id"] == plugin["id"]

    deleted_plugin = client.delete(
        f"/api/system/plugins/{plugin['id']}",
        headers=admin_headers,
    )
    assert deleted_plugin.status_code == 200
    stored_log = app.state.store.plugin_invocation_logs[invocation_log["id"]]
    assert stored_log["id"] == invocation_log["id"]
    assert stored_log["plugin_id"] is None
    assert stored_log["response_summary"]["json"]["commits"] == 8


def test_plugin_resource_delete_detects_scheduled_job_multi_references():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, primary_connection, primary_action = create_plugin_bundle(admin_headers)
    extra_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"header_name": "PRIVATE-TOKEN", "secret_ref": "vault/gitlab/extra"},
            "auth_type": "api_key_header",
            "endpoint_url": "https://gitlab-extra.example.com",
            "environment": "test",
            "name": "备用 GitLab",
            "plugin_id": plugin["id"],
            "request_config": {"headers": {}, "query": {}},
            "status": "active",
            "timeout_seconds": 30,
        },
        headers=admin_headers,
    ).json()["data"]
    backup_action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "fetch_backup_metrics",
            "connection_id": primary_connection["id"],
            "input_schema": {"type": "object"},
            "name": "拉取备用指标",
            "output_schema": {"type": "object"},
            "plugin_id": plugin["id"],
            "request_config": {
                "method": "GET",
                "mock_response_json": {"commits": 3},
                "path": "/api/v4/projects/1/backup-metrics",
            },
            "result_mapping": {"records_imported_path": "$.commits"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    job = client.post(
        "/api/system/scheduled-jobs",
        json={
            "enabled": True,
            "execution_mode": "deterministic",
            "job_type": "plugin_action_invoke",
            "name": "多动作删除保护作业",
            "plugin_action_ids": [primary_action["id"], backup_action["id"]],
            "plugin_connection_ids": [primary_connection["id"], extra_connection["id"]],
            "schedule_type": "manual",
            "source_system": "warehouse",
        },
        headers=admin_headers,
    ).json()["data"]

    blocked_action_delete = client.delete(
        f"/api/system/plugin-actions/{backup_action['id']}",
        headers=admin_headers,
    )
    assert blocked_action_delete.status_code == 409
    assert job["name"] in blocked_action_delete.text
    assert "定时作业" in blocked_action_delete.text

    blocked_connection_delete = client.delete(
        f"/api/system/plugin-connections/{extra_connection['id']}",
        headers=admin_headers,
    )
    assert blocked_connection_delete.status_code == 409
    assert job["name"] in blocked_connection_delete.text
    assert "定时作业" in blocked_connection_delete.text


def test_plugin_connection_patch_preserves_masked_secret_values():
    app.state.store.reset()
    admin_headers = auth_headers()
    _, connection, _ = create_plugin_bundle(admin_headers)

    response = client.patch(
        f"/api/system/plugin-connections/{connection['id']}",
        json={
            "auth_config": {"header_name": "PRIVATE-TOKEN", "secret_ref": "***"},
            "name": "测试 GitLab 更新",
            "request_config": {
                "headers": {
                    "Authorization": "***",
                    "X-Connection-Source": "connection-default-updated",
                },
                "query": connection["request_config"]["query"],
            },
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    patched = response.json()["data"]
    assert patched["name"] == "测试 GitLab 更新"
    persisted = app.state.store.plugin_connections[connection["id"]]
    assert persisted["auth_config"]["secret_ref"] == "vault/gitlab/token"
    assert persisted["request_config"]["headers"]["Authorization"] == "APPCODE connection-secret"
    assert (
        persisted["request_config"]["headers"]["X-Connection-Source"]
        == "connection-default-updated"
    )


def test_plugin_category_must_use_predefined_values():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.post(
        "/api/system/plugins",
        json={
            "category": "free_text_category",
            "code": "free_text_plugin",
            "name": "自由文本分类插件",
            "protocol": "http",
            "status": "active",
        },
        headers=admin_headers,
    )

    assert response.status_code == 400
    assert "Unsupported category" in response.text


def test_standard_plugins_are_seeded_and_immutable():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.get("/api/system/plugins", headers=admin_headers)
    assert response.status_code == 200
    plugins = response.json()["data"]["items"]
    by_code = {plugin["code"]: plugin for plugin in plugins}
    assert by_code["gitlab"]["is_system"] is True
    assert by_code["gitlab"]["category"] == "devops"
    assert by_code["gitlab"]["protocol"] == "http"
    assert by_code["github"]["is_system"] is True
    assert by_code["github"]["category"] == "devops"
    assert by_code["github"]["protocol"] == "http"
    assert by_code["email"]["is_system"] is True
    assert by_code["email"]["category"] == "collaboration"
    assert by_code["email"]["protocol"] == "http"
    assert by_code["ai_executor"]["is_system"] is True
    assert by_code["ai_executor"]["category"] == "ai_service"
    assert by_code["ai_executor"]["protocol"] == "runner_polling"

    patch_response = client.patch(
        f"/api/system/plugins/{by_code['gitlab']['id']}",
        json={"name": "被修改的 GitLab"},
        headers=admin_headers,
    )
    assert patch_response.status_code == 409
    assert "官方标准插件" in patch_response.text

    delete_response = client.delete(
        f"/api/system/plugins/{by_code['github']['id']}",
        headers=admin_headers,
    )
    assert delete_response.status_code == 409
    assert "官方标准插件" in delete_response.text

    email_patch_response = client.patch(
        f"/api/system/plugins/{by_code['email']['id']}",
        json={"name": "被修改的邮箱"},
        headers=admin_headers,
    )
    assert email_patch_response.status_code == 409
    assert "官方标准插件" in email_patch_response.text

    ai_executor_patch_response = client.patch(
        f"/api/system/plugins/{by_code['ai_executor']['id']}",
        json={"name": "被修改的 AI 执行器"},
        headers=admin_headers,
    )
    assert ai_executor_patch_response.status_code == 409
    assert "官方标准插件" in ai_executor_patch_response.text


def test_legacy_maxcompute_standard_plugin_is_demoted_to_custom_http_plugin():
    app.state.store.reset()
    admin_headers = auth_headers()
    app.state.store.integration_plugins["plugin_standard_aliyun_maxcompute"] = {
        "category": "data_warehouse",
        "code": "aliyun_maxcompute",
        "description": "官方标准阿里云 MaxCompute 插件",
        "id": "plugin_standard_aliyun_maxcompute",
        "is_system": True,
        "name": "阿里云 MaxCompute",
        "protocol": "mcp_http",
        "risk_level": "high",
        "status": "active",
        "template_version": "v1",
    }

    response = client.get("/api/system/plugins", headers=admin_headers)

    assert response.status_code == 200
    by_code = {plugin["code"]: plugin for plugin in response.json()["data"]["items"]}
    maxcompute = by_code["aliyun_maxcompute"]
    assert maxcompute["is_system"] is False
    assert maxcompute["protocol"] == "http"
    assert maxcompute["version_status"] == "custom"

    patch_response = client.patch(
        f"/api/system/plugins/{maxcompute['id']}",
        json={"name": "阿里云 MaxCompute HTTP"},
        headers=admin_headers,
    )

    assert patch_response.status_code == 200
    assert patch_response.json()["data"]["name"] == "阿里云 MaxCompute HTTP"


def test_standard_plugin_can_be_copied_as_custom_plugin_for_extension():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugins = client.get("/api/system/plugins", headers=admin_headers).json()["data"]["items"]
    github = {plugin["code"]: plugin for plugin in plugins}["github"]

    copy_response = client.post(
        f"/api/system/plugins/{github['id']}/copy",
        json={"code": "github_enterprise_custom", "name": "GitHub 企业版扩展"},
        headers=admin_headers,
    )

    assert copy_response.status_code == 200
    copied = copy_response.json()["data"]
    assert copied["code"] == "github_enterprise_custom"
    assert copied["name"] == "GitHub 企业版扩展"
    assert copied["is_system"] is False
    assert copied["source_plugin_id"] == github["id"]
    assert copied["template_version"] == "v1"
    assert copied["version_status"] == "custom"

    patch_response = client.patch(
        f"/api/system/plugins/{copied['id']}",
        json={"description": "可按企业规范自定义"},
        headers=admin_headers,
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["data"]["description"] == "可按企业规范自定义"


def test_standard_plugin_connections_store_platform_parameters():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugins = client.get("/api/system/plugins", headers=admin_headers).json()["data"]["items"]
    by_code = {plugin["code"]: plugin for plugin in plugins}

    missing_gitlab_token = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"header_name": "PRIVATE-TOKEN"},
            "auth_type": "api_key_header",
            "endpoint_url": "http://gitlab.local",
            "environment": "prod",
            "name": "GitLab 缺少 Token",
            "plugin_id": by_code["gitlab"]["id"],
            "request_config": {"query": {}},
            "status": "active",
        },
        headers=admin_headers,
    )
    assert missing_gitlab_token.status_code == 400
    assert missing_gitlab_token.json()["detail"]["message"] == "GitLab secret_ref is required"

    gitlab_token_only_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "PRIVATE-TOKEN",
                "secret_ref": "vault/gitlab/prod-token",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "http://gitlab.local",
            "environment": "prod",
            "name": "生产 GitLab Token",
            "plugin_id": by_code["gitlab"]["id"],
            "request_config": {"headers": {"X-GitLab-Instance": "corp"}, "query": {}},
            "status": "active",
        },
        headers=admin_headers,
    )
    assert gitlab_token_only_connection.status_code == 200
    gitlab_token_only_query = gitlab_token_only_connection.json()["data"]["request_config"]["query"]
    assert "api_version" not in gitlab_token_only_query
    assert "group_id" not in gitlab_token_only_query
    assert "project_id" not in gitlab_token_only_query
    assert "project_path" not in gitlab_token_only_query

    gitlab_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "PRIVATE-TOKEN",
                "secret_ref": "vault/gitlab/prod-token",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "http://gitlab.local",
            "environment": "prod",
            "name": "生产 GitLab",
            "plugin_id": by_code["gitlab"]["id"],
            "request_config": {
                "headers": {"X-GitLab-Instance": "corp"},
                "query": {
                    "gitlab_project_url": "http://gitlab.local/rd-platform/ai-brain.git",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    )
    assert gitlab_connection.status_code == 200
    assert gitlab_connection.json()["data"]["auth_config"]["header_name"] == "PRIVATE-TOKEN"
    assert gitlab_connection.json()["data"]["endpoint_url"] == "http://gitlab.local"
    gitlab_query = gitlab_connection.json()["data"]["request_config"]["query"]
    assert gitlab_query["api_version"] == "v4"
    assert gitlab_query["group_id"] == "rd-platform"
    assert gitlab_query["project_id"] == "rd-platform%2Fai-brain"
    assert gitlab_query["project_path"] == "rd-platform/ai-brain"
    assert "gitlab_project_url" not in gitlab_query

    github_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"token_ref": "vault/github/prod-token"},
            "auth_type": "bearer",
            "endpoint_url": "https://api.github.com",
            "environment": "prod",
            "name": "生产 GitHub",
            "plugin_id": by_code["github"]["id"],
            "request_config": {
                "headers": {"Accept": "application/vnd.github+json"},
                "query": {
                    "api_version": "2022-11-28",
                    "repository_url": "https://github.com/acme/ai-brain.git",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    )
    assert github_connection.status_code == 200
    assert github_connection.json()["data"]["auth_type"] == "bearer"
    github_query = github_connection.json()["data"]["request_config"]["query"]
    assert github_query["api_version"] == "2022-11-28"
    assert github_query["owner"] == "acme"
    assert github_query["repo"] == "ai-brain"
    assert "repository_url" not in github_query

    email_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "Authorization",
                "secret_ref": "vault/email/prod-token",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "https://mail-gateway.example.com/api/send",
            "environment": "prod",
            "name": "生产邮件网关",
            "plugin_id": by_code["email"]["id"],
            "request_config": {
                "headers": {"Content-Type": "application/json"},
                "query": {
                    "default_from": "noreply@example.com",
                    "mail_provider": "enterprise_mail_gateway",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    )
    assert email_connection.status_code == 200
    email_data = email_connection.json()["data"]
    assert email_data["auth_type"] == "api_key_header"
    assert email_data["auth_config"]["header_name"] == "Authorization"
    assert email_data["request_config"]["headers"]["Content-Type"] == "application/json"
    assert email_data["request_config"]["query"]["mail_provider"] == "enterprise_mail_gateway"


def test_plugin_connection_environment_must_use_predefined_values():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, _, _ = create_plugin_bundle(admin_headers)

    response = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "https://example.com",
            "environment": "production-cn",
            "name": "非法环境连接",
            "plugin_id": plugin["id"],
            "status": "active",
        },
        headers=admin_headers,
    )

    assert response.status_code == 400
    assert "Unsupported environment" in response.text


def test_plugin_connections_can_be_filtered_by_environment():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, test_connection, _ = create_plugin_bundle(admin_headers)
    prod_connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "https://gitlab-prod.example.com",
            "environment": "prod",
            "name": "生产 GitLab",
            "plugin_id": plugin["id"],
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.get(
        f"/api/system/plugin-connections?plugin_id={plugin['id']}&environment=prod",
        headers=admin_headers,
    )
    payload = response.json()["data"]

    assert response.status_code == 200
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == prod_connection["id"]
    assert payload["items"][0]["environment"] == "prod"
    assert payload["items"][0]["plugin_name"] == plugin["name"]
    assert payload["items"][0]["plugin_code"] == plugin["code"]
    assert test_connection["id"] not in {item["id"] for item in payload["items"]}

    invalid = client.get(
        "/api/system/plugin-connections?environment=production-cn",
        headers=admin_headers,
    )
    assert invalid.status_code == 400
    assert "Unsupported environment" in invalid.text


def test_plugin_connection_and_action_lists_use_repository_pagination_when_requested():
    repository = FakePluginPagingRepository()
    store = SimpleNamespace(repository=repository)

    connection_response = list_plugin_connections_response(
        current_store=store,
        environment="prod",
        keyword="gitlab",
        page=2,
        page_size=1,
        plugin_id="plugin_gitlab",
        sort_by="name",
        sort_order="asc",
        started_at=None,
        status="active",
        user=ADMIN_SERVICE_USER,
    )

    assert connection_response["total"] == 2
    assert connection_response["page"] == 2
    assert connection_response["page_size"] == 1
    assert connection_response["items"][0]["id"] == "plugin_connection_sql"
    assert connection_response["items"][0]["auth_config"] == {"token": "secret"}
    assert connection_response["items"][0]["plugin_name"] == "GitLab"
    assert connection_response["items"][0]["plugin_code"] == "gitlab"
    assert connection_response["query"]["name"] == "plugin_connections"
    assert connection_response["performance"]["p95_target_ms"] == 400
    assert repository.connection_count_kwargs == {
        "environment": "prod",
        "keyword": "gitlab",
        "plugin_id": "plugin_gitlab",
        "status": "active",
    }
    assert repository.connection_page_kwargs == {
        "environment": "prod",
        "keyword": "gitlab",
        "limit": 1,
        "offset": 1,
        "plugin_id": "plugin_gitlab",
        "sort_by": "name",
        "sort_order": "asc",
        "status": "active",
    }

    action_response = list_plugin_actions_response(
        current_store=store,
        keyword="repo",
        page=1,
        page_size=2,
        plugin_id="plugin_gitlab",
        sort_by="code",
        sort_order="desc",
        started_at=None,
        status="active",
        user=ADMIN_SERVICE_USER,
    )

    assert action_response["total"] == 3
    assert action_response["items"][0]["id"] == "plugin_action_sql"
    assert action_response["query"]["name"] == "plugin_actions"
    assert action_response["performance"]["p95_target_ms"] == 400
    assert repository.action_count_kwargs == {
        "keyword": "repo",
        "plugin_id": "plugin_gitlab",
        "status": "active",
    }
    assert repository.action_page_kwargs == {
        "keyword": "repo",
        "limit": 2,
        "offset": 0,
        "plugin_id": "plugin_gitlab",
        "sort_by": "code",
        "sort_order": "desc",
        "status": "active",
    }


def test_ai_executor_task_list_uses_repository_pagination_when_requested():
    repository = FakePluginPagingRepository()
    store = SimpleNamespace(repository=repository)

    response = list_ai_executor_tasks_response(
        ai_task_id="ai_task_001",
        current_store=store,
        page=2,
        page_size=1,
        runner_id="runner_sql",
        scheduled_job_run_id="scheduled_run_sql",
        sort_by="created_at",
        sort_order="desc",
        started_at=None,
        status="queued",
        user=SCOPED_PLUGIN_MANAGER_USER,
    )

    assert response["total"] == 3
    assert response["page"] == 2
    assert response["page_size"] == 1
    assert response["items"][0]["id"] == "ai_executor_task_sql"
    assert response["query"]["name"] == "ai_executor_tasks"
    assert response["performance"]["p95_target_ms"] == 400
    assert repository.ai_executor_task_count_kwargs == {
        "ai_task_id": "ai_task_001",
        "product_scope_ids": ["product_sql"],
        "runner_id": "runner_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "status": "queued",
    }
    assert repository.ai_executor_task_page_kwargs == {
        "ai_task_id": "ai_task_001",
        "limit": 1,
        "offset": 1,
        "product_scope_ids": ["product_sql"],
        "runner_id": "runner_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "sort_by": "created_at",
        "sort_order": "desc",
        "status": "queued",
    }


def test_plugin_invocation_log_list_uses_repository_pagination_when_requested():
    repository = FakePluginPagingRepository()
    store = SimpleNamespace(repository=repository)

    response = list_plugin_invocation_logs_response(
        action_id="plugin_action_sql",
        current_store=store,
        page=2,
        page_size=1,
        scheduled_job_id="scheduled_job_sql",
        scheduled_job_run_id="scheduled_run_sql",
        sort_by="created_at",
        sort_order="desc",
        started_at=None,
        status="succeeded",
        user=SCOPED_PLUGIN_MANAGER_USER,
    )

    assert response["total"] == 4
    assert response["page"] == 2
    assert response["page_size"] == 1
    assert response["items"][0]["id"] == "plugin_invocation_log_sql"
    assert response["items"][0]["request_summary"]["request_preview"]["headers"] == {
        "Authorization": "***",
    }
    assert response["query"]["name"] == "plugin_invocation_logs"
    assert response["performance"]["p95_target_ms"] == 500
    assert repository.invocation_log_count_kwargs == {
        "action_id": "plugin_action_sql",
        "product_scope_ids": ["product_sql"],
        "scheduled_job_id": "scheduled_job_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "status": "succeeded",
    }
    assert repository.invocation_log_page_kwargs == {
        "action_id": "plugin_action_sql",
        "limit": 1,
        "offset": 1,
        "product_scope_ids": ["product_sql"],
        "scheduled_job_id": "scheduled_job_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "sort_by": "created_at",
        "sort_order": "desc",
        "status": "succeeded",
    }


def test_result_write_record_list_uses_repository_pagination_when_requested():
    repository = FakePluginPagingRepository()
    store = SimpleNamespace(repository=repository)

    response = plugin_services.list_result_write_records_response(
        current_store=store,
        page=2,
        page_size=5,
        plugin_action_id="plugin_action_sql",
        scheduled_job_id="scheduled_job_sql",
        scheduled_job_run_id="scheduled_run_sql",
        sort_by="records_imported",
        sort_order="asc",
        started_at=None,
        status="succeeded",
        user=SCOPED_PLUGIN_MANAGER_USER,
        write_target="email_notifications",
    )

    assert response["total"] == 7
    assert response["page"] == 2
    assert response["page_size"] == 5
    assert response["items"][0]["id"] == "result_write_record_sql"
    assert response["items"][0]["records_imported"] == 2
    assert response["items"][0]["write_target_label"] == "邮件通知记录"
    assert response["query"]["name"] == "result_write_records"
    assert response["query"]["sort_by"] == "records_imported"
    assert response["performance"]["p95_target_ms"] == 500
    assert repository.result_write_record_count_kwargs == {
        "plugin_action_id": "plugin_action_sql",
        "product_scope_ids": ["product_sql"],
        "scheduled_job_id": "scheduled_job_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "status": "succeeded",
        "write_target": "email_notifications",
    }
    assert repository.result_write_record_page_kwargs == {
        "limit": 5,
        "offset": 5,
        "plugin_action_id": "plugin_action_sql",
        "product_scope_ids": ["product_sql"],
        "scheduled_job_id": "scheduled_job_sql",
        "scheduled_job_run_id": "scheduled_run_sql",
        "sort_by": "records_imported",
        "sort_order": "asc",
        "status": "succeeded",
        "write_target": "email_notifications",
    }


def test_plugin_lists_return_observability_metadata_when_paginated():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, action = create_plugin_bundle(admin_headers)

    connection_response = client.get(
        "/api/system/plugin-connections"
        f"?plugin_id={plugin['id']}&keyword=gitlab&page=1&page_size=1"
        "&sort_by=name&sort_order=asc",
        headers=admin_headers,
    )
    connection_payload = connection_response.json()["data"]

    assert connection_response.status_code == 200
    assert connection_payload["total"] == 1
    assert connection_payload["items"][0]["id"] == connection["id"]
    assert connection_payload["query"]["name"] == "plugin_connections"
    assert connection_payload["performance"]["p95_target_ms"] == 400

    action_response = client.get(
        "/api/system/plugin-actions"
        f"?plugin_id={plugin['id']}&keyword=daily&page=1&page_size=1"
        "&sort_by=code&sort_order=asc",
        headers=admin_headers,
    )
    action_payload = action_response.json()["data"]

    assert action_response.status_code == 200
    assert action_payload["total"] == 1
    assert action_payload["items"][0]["id"] == action["id"]
    assert action_payload["query"]["name"] == "plugin_actions"
    assert action_payload["performance"]["p95_target_ms"] == 400

    run_response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        json={"connection_id": connection["id"], "input_payload": {"timezone": "Asia/Shanghai"}},
        headers=admin_headers,
    )
    assert run_response.status_code == 200
    log_id = run_response.json()["data"]["id"]

    invocation_response = client.get(
        "/api/system/plugin-invocation-logs"
        f"?action_id={action['id']}&page=1&page_size=1"
        "&sort_by=created_at&sort_order=desc",
        headers=admin_headers,
    )
    invocation_payload = invocation_response.json()["data"]

    assert invocation_response.status_code == 200
    assert invocation_payload["total"] == 1
    assert invocation_payload["page"] == 1
    assert invocation_payload["page_size"] == 1
    assert invocation_payload["items"][0]["id"] == log_id
    assert invocation_payload["query"]["name"] == "plugin_invocation_logs"
    assert invocation_payload["performance"]["p95_target_ms"] == 500


def test_plugin_connection_can_be_tested_with_structured_result_and_audit():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, _, _ = create_plugin_bundle(admin_headers)
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {"mock_test_response": {"ok": True}},
            "auth_type": "none",
            "endpoint_url": "https://maxcompute.example.com/mcp",
            "environment": "sandbox",
            "name": "沙箱 MaxCompute",
            "plugin_id": plugin["id"],
            "request_config": {
                "headers": {"X-Request-Source": "connection-test"},
                "query": {"appCode": "demo", "start_pt": "{{current_date-7}}"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/test",
        headers=admin_headers,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["status"] == "succeeded"
    assert result["mocked"] is True
    assert result["environment"] == "sandbox"
    assert result["protocol"] == "http"
    assert result["request_summary"]["auth_config"]["mock_test_response"]["ok"] is True
    assert (
        result["request_summary"]["request_config"]["headers"]["X-Request-Source"]
        == "connection-test"
    )
    assert result["request_summary"]["request_config"]["query"]["appCode"] == "demo"
    assert result["request_summary"]["headers"]["X-Request-Source"] == "connection-test"
    assert (
        result["request_summary"]["header_sources"]["X-Request-Source"] == "request_config.headers"
    )
    assert (
        result["request_summary"]["curl_command"]
        == "curl -X GET -H 'X-Request-Source: connection-test' "
        "'https://maxcompute.example.com/mcp?appCode=demo&start_pt="
        f"{result['request_summary']['query']['start_pt']}'"
    )
    assert result["request_summary"]["masked_placeholder_headers"] == []
    assert result["request_summary"]["query"]["start_pt"].isdigit()
    assert (
        result["request_summary"]["original_request_config"]["query"]["start_pt"]
        == "{{current_date-7}}"
    )
    assert result["request_summary"]["variable_resolution_timezone"] == "UTC"
    assert result["request_summary"]["variable_resolutions"] == [
        {
            "expression": "{{current_date-7}}",
            "name": "current_date",
            "normalized_expression": "{{current_date-7}}",
            "offset_days": -7,
            "path": "query.start_pt",
            "resolved_text": result["request_summary"]["query"]["start_pt"],
            "resolved_value": result["request_summary"]["query"]["start_pt"],
            "status": "resolved",
            "token": "{{current_date-7}}",
        },
    ]
    assert result["action_template_draft"] == {
        "action_type": "http_request",
        "code": "test_sandbox_maxcompute",
        "connection_id": connection["id"],
        "description": "由连接测试请求回放生成，请确认请求路径、Params、Headers 和结果映射后保存。",
        "name": "沙箱 MaxCompute 请求动作",
        "plugin_id": plugin["id"],
        "request_config": {
            "headers": {"X-Request-Source": "connection-test"},
            "method": "GET",
            "path": "/mcp",
            "query": {"appCode": "demo", "start_pt": "{{current_date-7}}"},
        },
        "requires_human_review": False,
        "result_mapping": {"write_target": "scheduled_job_result"},
        "status": "draft",
    }
    assert result["scheduled_job_sample_seed"]["connection_id"] == connection["id"]
    assert result["scheduled_job_sample_seed"]["next_step"] == "copy_action_template_then_trial"
    assert result["scheduled_job_sample_seed"]["plugin_connection_id"] == connection["id"]
    assert result["scheduled_job_sample_seed"]["sample_source"] == "connection_test_response"
    assert result["scheduled_job_sample_seed"]["status"] == "ready"
    reuse_wizard = result["scheduled_job_sample_seed"]["reuse_wizard"]
    assert reuse_wizard["current_step"] == "connection_test"
    assert reuse_wizard["next_action"] == "copy_action_template_then_trial"
    assert reuse_wizard["primary_action_label"] == "复制动作模板并试运行"
    assert reuse_wizard["sample_source"] == "connection_test_response"
    assert reuse_wizard["status"] == "ready"
    assert reuse_wizard["can_continue"] is True
    assert reuse_wizard["current_step_label"] == "连接测试样例"
    assert reuse_wizard["completed_steps"] == 2
    assert reuse_wizard["blocked_steps"] == 0
    assert reuse_wizard["pending_steps"] == 2
    assert reuse_wizard["progress_percent"] == 50
    assert reuse_wizard["progress_label"] == "2/4 步已就绪"
    assert reuse_wizard["total_steps"] == 4
    assert "自动使用连接测试响应样例" in reuse_wizard["next_action_description"]
    assert [(item["key"], item["status"]) for item in reuse_wizard["handoff_summary"]] == [
        ("request_preview", "ready"),
        ("response_sample", "ready"),
        ("action_template", "ready"),
    ]
    assert reuse_wizard["missing_requirements"] == []
    assert [step["key"] for step in reuse_wizard["steps"]] == [
        "connection_test",
        "action_trial",
        "scheduled_job_dry_run",
        "scheduled_job_config",
    ]
    assert [step["status"] for step in reuse_wizard["steps"]] == [
        "succeeded",
        "ready",
        "pending",
        "pending",
    ]
    assert (
        result["scheduled_job_sample_seed"]["action_template_draft"]
        == result["action_template_draft"]
    )
    assert result["repair_suggestions"] == []
    assert result["test_history"][0]["checked_at"] == result["checked_at"]
    assert result["test_history"][0]["status"] == "succeeded"
    history_request = result["test_history"][0]["request_summary"]
    assert history_request["url"] == result["request_summary"]["url"]
    assert history_request["original_request_config"]["query"]["start_pt"] == "{{current_date-7}}"
    assert result["test_history"][0]["action_template_draft"]["code"] == "test_sandbox_maxcompute"
    assert (
        result["test_history"][0]["scheduled_job_sample_seed"]["sample_source"]
        == "connection_test_response"
    )
    assert "{{" not in result["request_summary"]["url"]
    assert result["response_summary"] == {}
    assert [step["name"] for step in result["diagnostics"]] == [
        "endpoint_configured",
        "protocol_supported",
        "auth_configured",
        "network_request",
    ]
    assert result["diagnostics"][-1]["status"] == "mocked"

    listed_after_test = client.get(
        f"/api/system/plugin-connections?plugin_id={plugin['id']}",
        headers=admin_headers,
    ).json()["data"]
    listed_connection = listed_after_test["items"][0]
    assert listed_connection["last_test_summary"] == {
        "checked_at": result["checked_at"],
        "error_code": None,
        "error_message": None,
        "failed_step": None,
        "latency_ms": result["latency_ms"],
        "mocked": True,
        "response_status_code": None,
        "status": "succeeded",
    }
    assert listed_connection["test_history"][0]["checked_at"] == result["checked_at"]
    listed_history_request = listed_connection["test_history"][0]["request_summary"]
    assert listed_history_request["url"] == result["request_summary"]["url"]

    audit_events = client.get("/api/audit/events", headers=admin_headers).json()["data"]["items"]
    assert "plugin_connection.test_succeeded" in [event["event_type"] for event in audit_events]


def test_http_plugin_connection_test_uses_configured_method_and_body(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, _, _ = create_plugin_bundle(admin_headers)
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "https://example.com/api/feedback",
            "environment": "default",
            "name": "用户反馈 POST 接口",
            "plugin_id": plugin["id"],
            "request_config": {
                "body": {"scope": "weekly"},
                "method": "POST",
                "query": {"start_pt": "{{current_date-7}}"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, size=-1):
            return b'{"ok": true}'

    def fake_urlopen(request, timeout):
        captured["body"] = request.data
        captured["method"] = request.get_method()
        captured["url"] = request.full_url
        return FakeResponse()

    monkeypatch.setattr(plugin_services, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/test",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert captured["method"] == "POST"
    assert json.loads(captured["body"].decode("utf-8")) == {"scope": "weekly"}
    result = response.json()["data"]
    assert result["status"] == "succeeded"
    assert result["request_summary"]["body"] == {"scope": "weekly"}
    assert result["request_summary"]["method"] == "POST"
    assert result["diagnostics"][-1]["detail"] == "HTTP POST 调用完成"


def test_plugin_connection_test_generates_repair_suggestions_for_failed_response(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, _, _ = create_plugin_bundle(admin_headers)
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {},
            "auth_type": "none",
            "endpoint_url": "https://maxcompute.example.com/api",
            "environment": "prod",
            "name": "生产 MaxCompute API",
            "plugin_id": plugin["id"],
            "request_config": {
                "headers": {"Authorization": "***"},
                "query": {"start_pt": "{{current_date-7}}"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    def fake_urlopen(request, timeout):
        raise plugin_services.HTTPError(
            request.full_url,
            400,
            "Bad Request",
            hdrs={},
            fp=None,
        )

    monkeypatch.setattr(plugin_services, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/test",
        headers=admin_headers,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["status"] == "failed"
    assert result["repair_suggestions"] == [
        {
            "code": "masked_header_placeholder",
            "detail": (
                "最终请求 Header 仍包含 *** 占位，请填写真实 Header 值，"
                "或把 Authorization/API Key 放到认证配置中统一生成。"
            ),
            "title": "替换脱敏 Header 占位",
        },
        {
            "code": "http_400_request_parameters",
            "detail": (
                "远端返回 HTTP 400，优先检查 Params、Headers、动态日期分区"
                "和请求路径是否符合第三方接口要求。"
            ),
            "title": "检查请求参数和日期分区",
        },
    ]
    assert result["test_history"][0]["repair_suggestions"] == result["repair_suggestions"]


def test_plugin_connection_test_auth_config_overrides_masked_authorization_header(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "data_warehouse",
            "code": "aliyun_maxcompute_gateway",
            "name": "阿里云 MaxCompute 网关",
            "protocol": "http",
            "risk_level": "high",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "Authorization",
                "secret_ref": "APPCODE real-authorization",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "https://example.aliyunapi.com/zqf_api/feedback",
            "environment": "prod",
            "name": "生产 MaxCompute API",
            "plugin_id": plugin["id"],
            "request_config": {
                "headers": {"Authorization": "***"},
                "query": {"start_pt": "{{current_date-7}}"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, size=-1):
            return b'{"ok": true}'

    def fake_urlopen(request, timeout):
        captured["headers"] = dict(request.header_items())
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(plugin_services, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/test",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert captured["headers"]["Authorization"] == "APPCODE real-authorization"
    result = response.json()["data"]
    assert result["status"] == "succeeded"
    assert result["request_summary"]["headers"]["Authorization"] == "APPCODE real-authorization"
    assert (
        result["request_summary"]["header_sources"]["Authorization"] == "auth_config.api_key_header"
    )
    assert result["request_summary"]["masked_placeholder_headers"] == []
    assert "{{" not in str(captured["url"])


def test_plugin_connection_test_sends_plain_authorization_without_auth_config(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "data_warehouse",
            "code": "aliyun_maxcompute_header_only",
            "name": "阿里云 MaxCompute Header",
            "protocol": "http",
            "risk_level": "high",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "https://example.aliyunapi.com/zqf_api/feedback",
            "environment": "prod",
            "name": "Header-only MaxCompute API",
            "plugin_id": plugin["id"],
            "request_config": {
                "headers": {"Authorization": "***"},
                "query": {"start_pt": "{{current_date-7}}"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, size=-1):
            return b'{"ok": true}'

    def fake_urlopen(request, timeout):
        captured["headers"] = dict(request.header_items())
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(plugin_services, "urlopen", fake_urlopen)

    response = client.post(
        f"/api/system/plugin-connections/{connection['id']}/test",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert captured["headers"]["Authorization"] == "***"
    result = response.json()["data"]
    assert result["status"] == "succeeded"
    assert result["error_code"] is None
    assert result["request_summary"]["headers"]["Authorization"] == "***"
    assert result["request_summary"]["masked_placeholder_headers"] == ["Authorization"]
    assert "{{" not in str(captured["url"])
    assert all(step["name"] != "request_headers_valid" for step in result["diagnostics"])


def test_plugin_system_variables_preview_includes_date_offsets():
    app.state.store.reset()
    admin_headers = auth_headers()

    response = client.get(
        "/api/system/plugin-system-variables?timezone=Asia/Shanghai",
        headers=admin_headers,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["timezone"] == "Asia/Shanghai"
    expressions = {item["expression"]: item for item in result["items"]}
    assert "{{current_date-7}}" in expressions
    assert expressions["{{current_date-7}}"]["value"].isdigit()


def test_plugin_input_mapping_resolves_dynamic_time_tokens_by_job_timezone():
    mapping = {
        "current_pt": "{{current_date}}",
        "date_iso": "{{date_iso-7}}",
        "nested": {"started_at": "{{today.start}}"},
        "start_pt": "{{current_date-7}}",
        "today_start_minus_7": "{{today.start-7}}",
        "week_end": "{{last_full_week.end}}",
        "week_start": "{{last_full_week.start}}",
    }

    resolved = resolve_plugin_input_mapping(
        mapping,
        {"timezone": "Asia/Shanghai"},
        now=datetime(2026, 6, 10, 8, 30, tzinfo=UTC),
    )

    assert resolved["current_pt"] == "20260610"
    assert resolved["date_iso"] == "2026-06-03"
    assert resolved["start_pt"] == "20260603"
    assert resolved["today_start_minus_7"] == "2026-06-03T00:00:00+08:00"
    assert resolved["week_start"] == "2026-06-01T00:00:00+08:00"
    assert resolved["week_end"] == "2026-06-08T00:00:00+08:00"
    assert resolved["nested"]["started_at"] == "2026-06-10T00:00:00+08:00"


def test_plugin_action_request_config_resolves_system_variable_expressions():
    action = {
        "request_config": {
            "headers": {"X-Run-Date": "{{current_date}}"},
            "method": "GET",
            "path": "/zqf_api/feedback",
            "query": {
                "end_pt": "{{current_date}}",
                "start_pt": "{{current_date-7}}",
                "window_start": "{{today.start-7}}",
            },
        },
    }

    resolved = resolve_action_request_config(
        action,
        {"timezone": "Asia/Shanghai"},
        now=datetime(2026, 6, 10, 8, 30, tzinfo=UTC),
    )

    assert resolved["headers"]["X-Run-Date"] == "20260610"
    assert resolved["query"]["end_pt"] == "20260610"
    assert resolved["query"]["start_pt"] == "20260603"
    assert resolved["query"]["window_start"] == "2026-06-03T00:00:00+08:00"


def test_records_imported_mapping_counts_array_values():
    response_summary = {"json": {"data": {"rows": [{"id": 1}, {"id": 2}]}}}

    assert (
        records_imported_from_mapping(
            response_summary,
            {"records_imported_path": "$.data.rows"},
        )
        == 2
    )
    assert (
        records_imported_from_mapping(
            {"json": [{"id": 1}, {"id": 2}, {"id": 3}]},
            {"records_imported_path": "$"},
        )
        == 3
    )


def test_json_path_mapping_supports_brackets_indexes_and_wildcards():
    response_summary = {
        "json": {
            "payload": {
                "data.rows": [
                    {"items": [{"id": "feedback-1"}, {"id": "feedback-2"}]},
                ],
                "deliveries": [
                    {"recipients": ["a@example.com", "b@example.com"]},
                    {"recipients": ["c@example.com"]},
                ],
            },
        },
    }

    assert (
        json_path_value(
            response_summary["json"],
            "$.payload['data.rows'][0].items[1].id",
        )
        == "feedback-2"
    )
    assert json_path_value(
        response_summary["json"],
        "$.payload.deliveries[*].recipients",
    ) == ["a@example.com", "b@example.com", "c@example.com"]
    assert (
        records_imported_from_mapping(
            response_summary,
            {"records_imported_path": "$.payload.deliveries[*].recipients"},
        )
        == 3
    )
    assert (
        result_write_preview(
            response_summary,
            {
                "recipients_path": "$.payload.deliveries[*].recipients",
                "write_target": "email_notifications",
            },
        )["candidate_count"]
        == 3
    )
    assert (
        result_write_preview(
            {"json": {"insights": [{"id": "insight-1"}, {"id": "insight-2"}]}},
            {
                "insights_path": "$.insights",
                "records_imported_path": "$.row_count",
                "write_target": "user_feedback_insights",
            },
        )["records_imported"]
        == 2
    )
    assert result_write_preview(
        {"json": {"bugs": [{"id": "bug-1"}, {"id": "bug-2"}]}},
        {
            "bugs_path": "$.bugs",
            "write_target": "bugs",
        },
    ) == {
        "candidate_count": 2,
        "records_imported": 2,
        "sample_records": [{"id": "bug-1"}, {"id": "bug-2"}],
        "write_target": "bugs",
        "write_target_label": "Bug 管理",
    }
    assert result_mapping_hits(
        {"json": {"data.rows": [{"id": "feedback-1"}]}},
        {"rows_path": "$['data.rows']"},
    ) == [
        {
            "key": "rows_path",
            "matched": True,
            "path": "$['data.rows']",
            "value_preview": [{"id": "feedback-1"}],
        }
    ]
    assert result_write_preview(
        {"json": {"document_id": "doc-001", "status": "updated"}},
        {
            "content_template": "{{result_summary}}",
            "document_id": "doc-001",
            "status_path": "$.status",
            "write_mode": "append",
            "write_target": "dingtalk_document",
        },
    ) == {
        "candidate_count": 1,
        "document_id": "doc-001",
        "records_imported": 1,
        "sample_records": ["{{result_summary}}"],
        "status": "updated",
        "write_mode": "append",
        "write_target": "dingtalk_document",
        "write_target_label": "钉钉文档",
    }
    assert result_write_preview(
        {"json": {"result": {"recordIds": ["rec-1", "rec-2"]}, "success": True}},
        {
            "base_id": "base-001",
            "records_template": '[{"cells":{"field_title":"测试"}}]',
            "table_id": "tbl-001",
            "write_target": "dingtalk_aitable_records",
        },
    ) == {
        "base_id": "base-001",
        "candidate_count": 2,
        "record_ids": ["rec-1", "rec-2"],
        "records_imported": 2,
        "sample_records": ['[{"cells":{"field_title":"测试"}}]'],
        "status": True,
        "table_id": "tbl-001",
        "write_target": "dingtalk_aitable_records",
        "write_target_label": "钉钉表格",
    }


def test_plugin_action_trial_returns_request_preview_and_mapping_hits():
    app.state.store.reset()
    admin_headers = auth_headers()
    _, connection, action = create_plugin_bundle(admin_headers)

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        json={
            "connection_id": connection["id"],
            "input_payload": {"timezone": "Asia/Shanghai"},
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["status"] == "succeeded"
    assert result["request_preview"]["method"] == "GET"
    assert result["request_preview"]["headers"]["X-Action-Source"] == "action-default"
    assert result["request_preview"]["headers"]["X-Connection-Source"] == "connection-default"
    assert result["request_preview"]["headers"]["X-Override"] == "action"
    assert result["request_preview"]["headers"]["PRIVATE-TOKEN"] == "vault/gitlab/token"
    assert result["request_preview"]["query"] == {
        "metric": "daily",
        "scope": "action",
        "shared_token": "gitlab",
    }
    assert result["response_summary"]["json"]["commits"] == 8
    assert result["mapping_hits"] == [
        {
            "key": "records_imported_path",
            "matched": True,
            "path": "$.commits",
            "value_preview": 8,
        }
    ]
    assert result["write_preview"] == {
        "candidate_count": 0,
        "preview_value": 8,
        "records_imported": 8,
        "sample_records": [],
        "write_target": "scheduled_job_result",
        "write_target_label": "定时作业结果",
    }
    dry_run_seed = result["scheduled_job_dry_run_seed"]
    assert dry_run_seed["connection_id"] == connection["id"]
    assert dry_run_seed["input_payload"] == {"timezone": "Asia/Shanghai"}
    assert dry_run_seed["plugin_action_id"] == action["id"]
    assert dry_run_seed["plugin_connection_id"] == connection["id"]
    assert dry_run_seed["plugin_input_mapping"] == {"timezone": "Asia/Shanghai"}
    assert dry_run_seed["plugin_output_mapping"] == action["result_mapping"]
    assert dry_run_seed["response_summary"] == result["response_summary"]
    assert dry_run_seed["sample_source"] == "action_trial_response"
    assert dry_run_seed["write_preview"] == result["write_preview"]
    assert dry_run_seed["reuse_wizard"]["current_step"] == "action_trial"
    assert dry_run_seed["reuse_wizard"]["next_action"] == "create_scheduled_job_draft"
    assert dry_run_seed["reuse_wizard"]["sample_source"] == "action_trial_response"
    assert dry_run_seed["reuse_wizard"]["status"] == "ready"
    assert dry_run_seed["reuse_wizard"]["can_continue"] is True
    assert dry_run_seed["reuse_wizard"]["current_step_label"] == "动作写入预览"
    assert dry_run_seed["reuse_wizard"]["completed_steps"] == 4
    assert dry_run_seed["reuse_wizard"]["blocked_steps"] == 0
    assert dry_run_seed["reuse_wizard"]["pending_steps"] == 0
    assert dry_run_seed["reuse_wizard"]["progress_percent"] == 100
    assert dry_run_seed["reuse_wizard"]["progress_label"] == "4/4 步已就绪"
    assert dry_run_seed["reuse_wizard"]["total_steps"] == 4
    assert "连接、动作、映射" in dry_run_seed["reuse_wizard"]["next_action_description"]
    assert [
        (item["key"], item["status"]) for item in dry_run_seed["reuse_wizard"]["handoff_summary"]
    ] == [
        ("response_sample", "ready"),
        ("input_mapping", "ready"),
        ("output_mapping", "ready"),
        ("write_preview", "ready"),
    ]
    assert dry_run_seed["reuse_wizard"]["missing_requirements"] == []
    sample_response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        json={
            "connection_id": connection["id"],
            "input_payload": {"timezone": "Asia/Shanghai"},
            "sample_response_summary": {"json": {"commits": 3}},
        },
        headers=admin_headers,
    )

    assert sample_response.status_code == 200
    sample_result = sample_response.json()["data"]
    assert sample_result["status"] == "succeeded"
    assert sample_result["sample_source"] == "connection_test_response"
    assert sample_result["response_summary"] == {"json": {"commits": 3}}
    assert sample_result["mapping_hits"][0]["value_preview"] == 3
    assert sample_result["write_preview"]["records_imported"] == 3
    assert sample_result["scheduled_job_dry_run_seed"]["sample_source"] == (
        "connection_test_response"
    )
    assert sample_result["scheduled_job_dry_run_seed"]["reuse_wizard"]["sample_source"] == (
        "connection_test_response"
    )
    assert sample_result["scheduled_job_dry_run_seed"]["reuse_wizard"]["progress_label"] == (
        "4/4 步已就绪"
    )
    assert sample_result["scheduled_job_dry_run_seed"]["reuse_wizard"]["progress_percent"] == 100
    assert (
        sample_result["scheduled_job_dry_run_seed"]["reuse_wizard"]["steps"][0]["status"]
        == "succeeded"
    )
    audit_events = client.get(
        f"/api/audit/events?event_type=plugin_action.trial_succeeded&subject_id={action['id']}",
        headers=admin_headers,
    ).json()["data"]["items"]
    assert len(audit_events) == 2
    audit_payload = next(
        event["payload"]
        for event in audit_events
        if event["payload"].get("sample_source") == "action_trial_response"
    )
    assert audit_payload == {
        "action_code": "fetch_daily_metrics",
        "action_id": action["id"],
        "connection_environment": "test",
        "connection_id": connection["id"],
        "error_code": None,
        "input_keys": ["timezone"],
        "latency_ms": audit_payload["latency_ms"],
        "plugin_code": "gitlab_metrics",
        "plugin_id": action["plugin_id"],
        "sample_source": "action_trial_response",
        "status": "succeeded",
        "write_target": "scheduled_job_result",
    }
    assert any(
        event["payload"].get("sample_source") == "connection_test_response"
        for event in audit_events
    )
    assert isinstance(audit_payload["latency_ms"], int)
    assert "vault/gitlab/token" not in str(audit_events)
    assert "PRIVATE-TOKEN" not in str(audit_events)


def test_plugin_action_trial_failure_writes_lightweight_audit():
    app.state.store.reset()
    admin_headers = auth_headers()

    plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "devops",
            "code": "local_scanner",
            "name": "本地扫描器",
            "protocol": "mcp_stdio",
            "risk_level": "high",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_type": "none",
            "endpoint_url": "stdio://local-scanner",
            "environment": "sandbox",
            "name": "沙箱本地扫描器",
            "plugin_id": plugin["id"],
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "mcp_tool",
            "code": "scan_local_repository",
            "connection_id": connection["id"],
            "name": "扫描本地仓库",
            "plugin_id": plugin["id"],
            "request_config": {"tool_name": "scanner.scan_repository"},
            "result_mapping": {"write_target": "code_inspection_reports"},
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        json={
            "connection_id": connection["id"],
            "input_payload": {"repository": "rd-brain", "secret": "do-not-persist"},
        },
        headers=admin_headers,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["status"] == "failed"
    assert result["error_code"] == "PLUGIN_PROTOCOL_UNSUPPORTED"
    assert result["write_preview"]["write_target"] == "code_inspection_reports"

    audit_events = client.get(
        f"/api/audit/events?event_type=plugin_action.trial_failed&subject_id={action['id']}",
        headers=admin_headers,
    ).json()["data"]["items"]
    assert len(audit_events) == 1
    audit_payload = audit_events[0]["payload"]
    assert audit_payload == {
        "action_code": "scan_local_repository",
        "action_id": action["id"],
        "connection_environment": "sandbox",
        "connection_id": connection["id"],
        "error_code": "PLUGIN_PROTOCOL_UNSUPPORTED",
        "input_keys": ["repository", "secret"],
        "latency_ms": audit_payload["latency_ms"],
        "plugin_code": "local_scanner",
        "plugin_id": plugin["id"],
        "sample_source": "action_trial_response",
        "status": "failed",
        "write_target": "code_inspection_reports",
    }
    assert isinstance(audit_payload["latency_ms"], int)
    assert "do-not-persist" not in str(audit_events)
    assert "scanner.scan_repository" not in str(audit_events)


def test_plugin_action_trial_returns_write_preview_for_code_inspection_mapping():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, _ = create_plugin_bundle(admin_headers)

    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "scan_repository_alerts",
            "connection_id": connection["id"],
            "input_schema": {"type": "object"},
            "name": "扫描仓库告警",
            "output_schema": {"type": "object"},
            "plugin_id": plugin["id"],
            "request_config": {
                "method": "GET",
                "mock_response_json": {
                    "payload": {
                        "alerts": [
                            {
                                "file_path": "src/config.py",
                                "line_number": 12,
                                "rule_id": "SEC001",
                                "severity": "critical",
                                "title": "Hardcoded key",
                            }
                        ],
                        "branch": "main",
                        "commit": "abc1234",
                        "repository": "repo_001",
                        "risk": "critical",
                        "summary": "1 critical issue found.",
                    }
                },
                "path": "/alerts",
            },
            "result_mapping": {
                "branch_path": "$.payload.branch",
                "commit_sha_path": "$.payload.commit",
                "findings_path": "$.payload.alerts",
                "repository_id_path": "$.payload.repository",
                "risk_level_path": "$.payload.risk",
                "summary_path": "$.payload.summary",
                "write_target": "code_inspection_reports",
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        headers=admin_headers,
        json={"connection_id": connection["id"], "input_payload": {}},
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["write_preview"] == {
        "candidate_count": 1,
        "records_imported": 1,
        "report_preview": {
            "branch": "main",
            "commit_sha": "abc1234",
            "repository_id": "repo_001",
            "risk_level": "critical",
            "summary": "1 critical issue found.",
        },
        "sample_records": [
            {
                "file_path": "src/config.py",
                "line_number": 12,
                "rule_id": "SEC001",
                "severity": "critical",
                "title": "Hardcoded key",
            }
        ],
        "write_target": "code_inspection_reports",
        "write_target_label": "代码巡检报告",
    }


def test_plugin_action_trial_returns_write_preview_for_email_notification_mapping():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugins = client.get("/api/system/plugins", headers=admin_headers).json()["data"]["items"]
    email_plugin = {plugin["code"]: plugin for plugin in plugins}["email"]

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "Authorization",
                "secret_ref": "vault/email/prod-token",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "https://mail-gateway.example.com/api",
            "environment": "prod",
            "name": "生产邮件网关",
            "plugin_id": email_plugin["id"],
            "request_config": {
                "headers": {"Content-Type": "application/json"},
                "query": {
                    "default_to": "owner@example.com",
                    "mail_provider": "enterprise_mail_gateway",
                },
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "send_email_notification",
            "connection_id": connection["id"],
            "name": "发送邮件通知",
            "plugin_id": email_plugin["id"],
            "request_config": {
                "method": "POST",
                "mock_response_json": {
                    "message_id": "mail_001",
                    "recipients": ["owner@example.com", "security@example.com"],
                    "status": "queued",
                    "subject": "代码巡检完成",
                },
                "path": "/messages/send",
            },
            "result_mapping": {
                "delivery_id_path": "$.message_id",
                "delivery_status_path": "$.status",
                "recipients_path": "$.recipients",
                "subject_path": "$.subject",
                "write_target": "email_notifications",
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]

    response = client.post(
        f"/api/system/plugin-actions/{action['id']}/trial",
        headers=admin_headers,
        json={"connection_id": connection["id"], "input_payload": {}},
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["write_preview"] == {
        "candidate_count": 2,
        "delivery_id": "mail_001",
        "delivery_status": "queued",
        "records_imported": 1,
        "sample_records": ["owner@example.com", "security@example.com"],
        "subject": "代码巡检完成",
        "write_target": "email_notifications",
        "write_target_label": "邮件通知记录",
    }


def test_scheduled_job_can_invoke_configured_plugin_action_with_snapshots_and_logs():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, action = create_plugin_bundle(admin_headers)

    job = client.post(
        "/api/system/scheduled-jobs",
        json={
            "enabled": True,
            "execution_mode": "deterministic",
            "interval_seconds": 3600,
            "job_type": "plugin_action_invoke",
            "name": "定时拉取 GitLab 指标",
            "plugin_action_id": action["id"],
            "plugin_connection_id": connection["id"],
            "plugin_input_mapping": {"window": "last_success_to_now"},
            "plugin_output_mapping": {"records_imported_path": "$.commits"},
            "schedule_type": "interval",
            "source_system": "gitlab",
        },
        headers=admin_headers,
    )
    assert job.status_code == 200
    job_data = job.json()["data"]
    assert job_data["plugin_action_id"] == action["id"]

    run_response = client.post(
        f"/api/system/scheduled-jobs/{job_data['id']}/run",
        headers=admin_headers,
    )

    assert run_response.status_code == 200
    run = run_response.json()["data"]
    assert run["status"] == "succeeded"
    assert run["plugin_invocation_log_id"].startswith("plugin_invocation_log_")
    assert run["resolved_plugin_snapshot"]["plugin"]["id"] == plugin["id"]
    assert (
        run["resolved_plugin_snapshot"]["connection"]["auth_config"]["secret_ref"]
        == "vault/gitlab/token"
    )
    assert run["resolved_plugin_snapshot"]["action"]["id"] == action["id"]
    assert run["result_summary"]["plugin"]["status"] == "succeeded"
    assert run["result_summary"]["plugin"]["response_summary"]["json"]["commits"] == 8
    run_request_preview = run["result_summary"]["plugin"]["request_summary"]["request_preview"]
    assert run_request_preview["headers"]["Authorization"] == "***"
    assert run_request_preview["headers"]["PRIVATE-TOKEN"] == "***"
    assert run_request_preview["headers"]["X-Action-Source"] == "action-default"

    logs = client.get(
        f"/api/system/plugin-invocation-logs?scheduled_job_id={job_data['id']}",
        headers=admin_headers,
    ).json()["data"]
    assert logs["total"] == 1
    assert logs["items"][0]["id"] == run["plugin_invocation_log_id"]
    assert logs["items"][0]["status"] == "succeeded"
    log_request_preview = logs["items"][0]["request_summary"]["request_preview"]
    assert log_request_preview["headers"]["Authorization"] == "***"
    assert log_request_preview["headers"]["PRIVATE-TOKEN"] == "***"
    assert log_request_preview["headers"]["X-Connection-Source"] == "connection-default"


def test_scheduled_email_action_run_exposes_notification_write_preview():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugins = client.get("/api/system/plugins", headers=admin_headers).json()["data"]["items"]
    email_plugin = {plugin["code"]: plugin for plugin in plugins}["email"]

    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {
                "header_name": "Authorization",
                "secret_ref": "vault/email/prod-token",
            },
            "auth_type": "api_key_header",
            "endpoint_url": "https://mail-gateway.example.com/api",
            "environment": "prod",
            "name": "生产邮件网关",
            "plugin_id": email_plugin["id"],
            "request_config": {
                "headers": {"Content-Type": "application/json"},
                "query": {"default_to": "owner@example.com"},
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "send_email_notification",
            "connection_id": connection["id"],
            "name": "发送邮件通知",
            "plugin_id": email_plugin["id"],
            "request_config": {
                "headers": {"Content-Type": "application/json"},
                "method": "POST",
                "mock_response_json": {
                    "message_id": "mail_001",
                    "recipients": ["owner@example.com"],
                    "status": "queued",
                    "subject": "定时作业完成",
                },
                "path": "/messages/send",
                "query": {
                    "body_template": "{{result_summary}}",
                    "subject_template": "{{subject_template}}",
                    "to": "{{default_to}}",
                },
            },
            "result_mapping": {
                "delivery_id_path": "$.message_id",
                "delivery_status_path": "$.status",
                "recipients_path": "$.recipients",
                "subject_path": "$.subject",
                "write_target": "email_notifications",
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    job = client.post(
        "/api/system/scheduled-jobs",
        json={
            "enabled": True,
            "execution_mode": "deterministic",
            "job_type": "plugin_action_invoke",
            "name": "定时发送运行通知",
            "plugin_action_id": action["id"],
            "plugin_connection_id": connection["id"],
            "schedule_type": "manual",
            "source_system": "email",
        },
        headers=admin_headers,
    ).json()["data"]

    run_response = client.post(
        f"/api/system/scheduled-jobs/{job['id']}/run",
        headers=admin_headers,
    )

    assert run_response.status_code == 200
    run = run_response.json()["data"]
    result_action = run["result_summary"]["execution_nodes"]["result_action"]
    assert run["records_imported"] == 1
    assert result_action["records_imported"] == 1
    assert result_action["write_target"] == "email_notifications"
    assert result_action["write_target_label"] == "邮件通知记录"
    assert result_action["feedback"]["delivery_id"] == "mail_001"
    assert result_action["feedback"]["delivery_status"] == "queued"
    assert result_action["feedback"]["subject"] == "定时作业完成"
    assert result_action["feedback"]["sample_records"] == ["owner@example.com"]

    records_response = client.get(
        "/api/system/result-write-records?write_target=email_notifications",
        headers=admin_headers,
    )

    assert records_response.status_code == 200
    records_payload = records_response.json()["data"]
    assert records_payload["total"] == 1
    record = records_payload["items"][0]
    assert record["id"] == f"result_write_record_{run['id']}"
    assert record["write_target"] == "email_notifications"
    assert record["write_target_label"] == "邮件通知记录"
    assert record["status"] == "succeeded"
    assert record["source_type"] == "scheduled_job_run"
    assert record["scheduled_job_id"] == job["id"]
    assert record["scheduled_job_run_id"] == run["id"]
    assert record["plugin_action_id"] == action["id"]
    assert record["plugin_invocation_log_id"] == run["plugin_invocation_log_id"]
    assert record["records_imported"] == 1
    assert record["summary_fields"]["delivery_id"] == "mail_001"
    assert record["summary_fields"]["delivery_status"] == "queued"
    assert record["summary_fields"]["subject"] == "定时作业完成"
    assert record["summary_fields"]["sample_records"] == ["owner@example.com"]

    run_records_response = client.get(
        f"/api/system/result-write-records?scheduled_job_run_id={run['id']}",
        headers=admin_headers,
    )

    assert run_records_response.status_code == 200
    run_records_payload = run_records_response.json()["data"]
    assert run_records_payload["total"] == 1
    assert run_records_payload["items"][0]["id"] == f"result_write_record_{run['id']}"

    paged_records_response = client.get(
        "/api/system/result-write-records?write_target=email_notifications&page=1&page_size=1&sort_by=created_at&sort_order=desc",
        headers=admin_headers,
    )
    assert paged_records_response.status_code == 200
    paged_payload = paged_records_response.json()["data"]
    assert paged_payload["page"] == 1
    assert paged_payload["page_size"] == 1
    assert paged_payload["total"] == 1
    assert paged_payload["items"][0]["id"] == f"result_write_record_{run['id']}"
    assert paged_payload["query"]["name"] == "result_write_records"
    assert paged_payload["query"]["sort_by"] == "created_at"
    assert paged_payload["performance"]["result_count"] == 1

    invalid_sort_response = client.get(
        "/api/system/result-write-records?page=1&page_size=1&sort_by=unknown",
        headers=admin_headers,
    )
    assert invalid_sort_response.status_code == 400
    assert invalid_sort_response.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_result_write_records_support_future_write_targets_from_action_logs():
    app.state.store.reset()
    admin_headers = auth_headers()
    plugin, connection, action = create_plugin_bundle(admin_headers)
    action["result_mapping"] = {
        "records_imported_path": "$.external_ticket_id",
        "write_target": "external_ticket_records",
    }
    app.state.store.plugin_actions[action["id"]] = action

    invoke_response = client.post(
        f"/api/system/plugin-actions/{action['id']}/invoke",
        headers=admin_headers,
        json={"connection_id": connection["id"], "input_payload": {}},
    )
    assert invoke_response.status_code == 200
    invocation_log = invoke_response.json()["data"]

    records_response = client.get(
        "/api/system/result-write-records?write_target=external_ticket_records",
        headers=admin_headers,
    )

    assert records_response.status_code == 200
    payload = records_response.json()["data"]
    assert payload["total"] == 1
    record = payload["items"][0]
    assert record["id"] == f"result_write_record_{invocation_log['id']}"
    assert record["write_target"] == "external_ticket_records"
    assert record["write_target_label"] == "external_ticket_records"
    assert record["source_type"] == "plugin_invocation_log"
    assert record["plugin_action_id"] == action["id"]
    assert record["plugin_invocation_log_id"] == invocation_log["id"]
    assert record["status"] == "succeeded"
    assert record["preview"]["write_target"] == "external_ticket_records"


def test_maxcompute_weekly_feedback_job_creates_user_feedback_insights(monkeypatch):
    app.state.store.reset()
    admin_headers = auth_headers()
    product = create_product(admin_headers)
    skill = client.post(
        "/api/system/ai-skills",
        json={
            "code": "weekly_feedback_analysis",
            "name": "每周反馈分析",
            "prompt_template": "分析 MaxCompute 用户反馈明细，提取高价值用户洞察。",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    model_gateway = client.post(
        "/api/system/model-gateway-configs",
        json={
            "api_key": "sk-scheduled-job",
            "base_url": "https://llm.example.com/v1",
            "default_chat_model": "scheduled-job-model",
            "name": "定时作业模型",
            "provider": "openai_compatible",
            "status": "active",
            "timeout_seconds": 12,
        },
        headers=admin_headers,
    ).json()["data"]
    agent = client.post(
        "/api/system/ai-agents",
        json={
            "brain_app_id": "rd_brain",
            "code": "weekly_feedback_agent",
            "default_skill_ids": [skill["id"]],
            "model_gateway_config_id": model_gateway["id"],
            "name": "每周反馈 Agent",
            "status": "active",
            "system_prompt": "你负责分析 MaxCompute 用户反馈数据并输出结构化洞察。",
        },
        headers=admin_headers,
    ).json()["data"]
    knowledge = client.post(
        "/api/knowledge/documents",
        json={
            "content": (
                "支付页提交后无响应时，应优先排查订单幂等锁、支付回调超时和前端按钮防重复提交状态。"
            ),
            "doc_type": "runbook",
            "permission_roles": ["admin"],
            "product_id": product["id"],
            "tags": ["支付体验", "排障知识"],
            "title": "支付页无响应排障知识",
        },
        headers=admin_headers,
    ).json()["data"]

    model_calls: list[dict[str, object]] = []

    class FakeModelResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "insights": [
                                            {
                                                "content": (
                                                    "AI 分析发现支付页提交后无响应集中出现，"
                                                    "建议优先排查试用转化阻断。"
                                                ),
                                                "feedback_type": "complaint",
                                                "product_id": product["id"],
                                                "sentiment": "negative",
                                                "source_channel": "maxcompute_weekly_ai",
                                                "tags": ["支付体验", "AI洞察"],
                                            }
                                        ],
                                        "row_count": 18,
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        },
                    ],
                    "usage": {"completion_tokens": 24, "prompt_tokens": 60, "total_tokens": 84},
                },
                ensure_ascii=False,
            ).encode("utf-8")

    def fake_model_urlopen(request, timeout):
        model_calls.append(
            {
                "body": request.data.decode("utf-8"),
                "headers": dict(request.header_items()),
                "timeout": timeout,
                "url": request.full_url,
            },
        )
        return FakeModelResponse()

    monkeypatch.setattr(scheduled_job_ai_processing_service, "urlopen", fake_model_urlopen)

    plugin = client.post(
        "/api/system/plugins",
        json={
            "category": "data_warehouse",
            "code": "aliyun_maxcompute",
            "description": "通过 HTTP 查询 MaxCompute 用户反馈表",
            "name": "阿里云 MaxCompute",
            "protocol": "http",
            "risk_level": "high",
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    connection = client.post(
        "/api/system/plugin-connections",
        json={
            "auth_config": {},
            "auth_type": "none",
            "endpoint_url": "https://ai-brain-maxcompute-http.internal/app_data",
            "environment": "prod",
            "max_retries": 1,
            "name": "生产 MaxCompute HTTP",
            "plugin_id": plugin["id"],
            "status": "active",
            "timeout_seconds": 120,
        },
        headers=admin_headers,
    ).json()["data"]
    action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "fetch_weekly_user_feedback",
            "connection_id": connection["id"],
            "input_schema": {"type": "object"},
            "name": "获取本周用户反馈数据",
            "output_schema": {"type": "object"},
            "plugin_id": plugin["id"],
            "request_config": {
                "mock_response_json": {
                    "insights": [
                        {
                            "content": "本周 18 条反馈集中提到支付页提交后无响应，影响试用转化。",
                            "feedback_type": "complaint",
                            "product_id": product["id"],
                            "sentiment": "negative",
                            "source_channel": "maxcompute_weekly_ai",
                            "tags": ["支付体验", "高价值洞察"],
                        }
                    ],
                    "row_count": 18,
                },
                "method": "GET",
                "path": "",
                "query": {
                    "end_pt": "{{current_date}}",
                    "pageNum": "1",
                    "pageSize": "100",
                    "start_pt": "{{current_date-7}}",
                },
            },
            "result_mapping": {
                "insights_path": "$.insights",
                "records_imported_path": "$.row_count",
                "write_target": "user_feedback_insights",
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    archive_action = client.post(
        "/api/system/plugin-actions",
        json={
            "action_type": "http_request",
            "code": "archive_weekly_user_feedback_result",
            "connection_id": connection["id"],
            "input_schema": {"type": "object"},
            "name": "保存本周用户反馈分析结果",
            "output_schema": {"type": "object"},
            "plugin_id": plugin["id"],
            "request_config": {
                "method": "POST",
                "path": "/archive",
            },
            "result_mapping": {
                "records_imported_path": "$.row_count",
                "write_target": "scheduled_job_result",
            },
            "status": "active",
        },
        headers=admin_headers,
    ).json()["data"]
    job = client.post(
        "/api/system/scheduled-jobs",
        json={
            "agent_id": agent["id"],
            "enabled": True,
            "execution_mode": "ai_generated",
            "job_type": "user_feedback_insight_extract",
            "knowledge_document_ids": [knowledge["id"]],
            "model_gateway_config_id": model_gateway["id"],
            "name": "每周 MaxCompute 用户反馈洞察提取",
            "plugin_action_id": action["id"],
            "plugin_action_ids": [action["id"], archive_action["id"]],
            "plugin_connection_id": connection["id"],
            "plugin_input_mapping": {
                "time_field": "created_at",
                "week_end": "this_monday_00:00:00",
                "week_start": "last_monday_00:00:00",
            },
            "schedule_type": "cron",
            "cron_expression": "0 9 * * MON",
            "skill_ids": [skill["id"]],
            "source_system": "aliyun-maxcompute",
            "timezone": "Asia/Shanghai",
        },
        headers=admin_headers,
    ).json()["data"]

    run_response = client.post(
        f"/api/system/scheduled-jobs/{job['id']}/run",
        headers=admin_headers,
    )

    assert run_response.status_code == 200
    run = run_response.json()["data"]
    assert run["status"] == "succeeded"
    assert run["records_imported"] == 1
    collector_run = app.state.store.collector_runs[run["collector_run_id"]]
    assert collector_run["collector_type"] == "user_feedback"
    assert run["result_summary"]["insights_created"] == 1
    assert run["result_summary"]["processing"]["skill_codes"] == ["weekly_feedback_analysis"]
    assert run["result_summary"]["plugin"]["response_summary"]["json"]["row_count"] == 18
    assert run["result_summary"]["write_target"] == "user_feedback_insights"
    assert model_calls and model_calls[0]["url"] == "https://llm.example.com/v1/chat/completions"
    assert model_calls[0]["timeout"] == 12
    model_body = json.loads(str(model_calls[0]["body"]))
    assert model_body["model"] == "scheduled-job-model"
    assert model_body["response_format"] == {"type": "json_object"}
    user_payload = json.loads(model_body["messages"][1]["content"])
    assert user_payload["knowledge_references"][0]["document_id"] == knowledge["id"]
    assert "支付页提交后无响应" in user_payload["knowledge_references"][0]["content"]
    execution_nodes = run["result_summary"]["execution_nodes"]
    assert execution_nodes["data_connection"]["connection_environment"] == "prod"
    assert execution_nodes["data_connection"]["records_imported"] == 18
    assert execution_nodes["data_connection"]["input_mapping"]["time_field"] == "created_at"
    request_preview = execution_nodes["data_connection"]["request_summary"]["request_preview"]
    assert request_preview["method"] == "GET"
    assert request_preview["protocol"] == "http"
    assert str(request_preview["query"]["start_pt"]).isdigit()
    assert str(request_preview["query"]["end_pt"]).isdigit()
    assert request_preview["url"].startswith("https://ai-brain-maxcompute-http.internal/app_data")
    assert execution_nodes["data_connection"]["response_summary"]["json"]["row_count"] == 18
    assert execution_nodes["skill_processing"]["status"] == "succeeded"
    assert execution_nodes["skill_processing"]["model_gateway_called"] is True
    assert (
        execution_nodes["skill_processing"]["input"]["knowledge_references"][0]["document_id"]
        == knowledge["id"]
    )
    assert execution_nodes["skill_processing"]["model_log_id"].startswith("model_log_")
    assert execution_nodes["skill_processing"]["processing_mode"] == "model_gateway_json_transform"
    assert execution_nodes["skill_processing"]["output"]["candidate_count"] == 1
    assert "AI 分析发现支付页提交后无响应" in str(
        execution_nodes["skill_processing"]["output"]["processed_json"],
    )
    assert execution_nodes["result_action"]["created_ids"][0].startswith("feedback_")
    assert execution_nodes["result_action"]["write_target"] == "user_feedback_insights"
    assert [item["action_id"] for item in execution_nodes["result_actions"]] == [
        action["id"],
        archive_action["id"],
    ]
    assert execution_nodes["result_actions"][0]["records_imported"] == 1
    assert execution_nodes["result_actions"][1]["write_target"] == "scheduled_job_result"
    assert execution_nodes["result_actions"][1]["feedback"]["candidate_count"] == 1
    assert execution_nodes["result_actions"][1]["feedback"]["stored_in_run_result"] is True
    assert execution_nodes["result_actions"][1]["records_imported"] == 0
    assert run["result_summary"]["write_targets"] == [
        "user_feedback_insights",
        "scheduled_job_result",
    ]
    trace_graph = run["result_summary"]["trace_graph"]
    assert [node["id"] for node in trace_graph["nodes"]] == [
        "data_connection",
        "runner_execution",
        "skill_processing",
        "result_action_1",
        "result_action_2",
    ]
    assert {"from": "skill_processing", "to": "result_action_1"} in trace_graph["edges"]
    trace_nodes_by_id = {node["id"]: node for node in trace_graph["nodes"]}
    assert trace_nodes_by_id["result_action_1"]["input"]["action_id"] == action["id"]
    assert trace_nodes_by_id["result_action_2"]["input"]["action_id"] == archive_action["id"]
    result_records = client.get(
        f"/api/system/result-write-records?scheduled_job_run_id={run['id']}",
        headers=admin_headers,
    ).json()["data"]
    assert result_records["total"] == 2
    assert [item["id"] for item in result_records["items"]] == [
        f"result_write_record_{run['id']}",
        f"result_write_record_{run['id']}_2",
    ]
    assert [item["write_target"] for item in result_records["items"]] == [
        "user_feedback_insights",
        "scheduled_job_result",
    ]
    assert [item["plugin_action_id"] for item in result_records["items"]] == [
        action["id"],
        archive_action["id"],
    ]

    feedback_items = client.get(
        f"/api/insights/user-feedback?product_id={product['id']}",
        headers=admin_headers,
    ).json()["data"]
    assert feedback_items["total"] == 1
    assert feedback_items["items"][0]["source_channel"] == "maxcompute_weekly_ai"
    assert "AI 分析发现支付页提交后无响应" in feedback_items["items"][0]["content"]

    run_audit_events = client.get(
        f"/api/audit/events?event_type=scheduled_job_run.succeeded&subject_id={run['id']}",
        headers=admin_headers,
    ).json()["data"]["items"]
    audit_payload = run_audit_events[0]["payload"]
    assert audit_payload["agent_id"] == agent["id"]
    assert audit_payload["execution_mode"] == "ai_generated"
    assert audit_payload["job_type"] == "user_feedback_insight_extract"
    assert audit_payload["knowledge_document_ids"] == [knowledge["id"]]
    assert audit_payload["model_gateway_called"] is True
    assert audit_payload["model_gateway_config_id"] == model_gateway["id"]
    assert audit_payload["plugin_action_code"] == "fetch_weekly_user_feedback"
    assert audit_payload["plugin_action_id"] == action["id"]
    assert audit_payload["plugin_action_ids"] == [action["id"], archive_action["id"]]
    assert audit_payload["plugin_code"] == "aliyun_maxcompute"
    assert audit_payload["plugin_connection_environment"] == "prod"
    assert audit_payload["plugin_connection_id"] == connection["id"]
    assert audit_payload["plugin_invocation_log_id"] == run["plugin_invocation_log_id"]
    assert audit_payload["records_imported"] == 1
    assert audit_payload["result_write_target"] == "user_feedback_insights"
    assert audit_payload["scheduled_job_id"] == job["id"]
    assert audit_payload["skill_ids"] == [skill["id"]]
    assert audit_payload["status"] == "succeeded"
    assert audit_payload["trigger_type"] == "manual"
