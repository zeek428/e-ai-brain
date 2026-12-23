from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_cleanup_module():
    script_path = REPO_ROOT / "scripts" / "cleanup_nonkeep_products.py"
    spec = importlib.util.spec_from_file_location("cleanup_nonkeep_products", script_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_cleanup_script_is_executable_and_supports_plan_and_execute():
    script_path = REPO_ROOT / "scripts" / "cleanup_nonkeep_products.py"
    sql_path = REPO_ROOT / "scripts" / "sql" / "cleanup_nonkeep_products.sql"
    assert script_path.exists()
    assert sql_path.exists()
    assert script_path.stat().st_mode & 0o111

    module = _load_cleanup_module()
    assert module.DEFAULT_KEEP_PRODUCT_CODES == (
        "e-ai-brain-produce",
        "ai-brain",
        "zuiqingfeng",
    )
    assert module.DEFAULT_FEEDBACK_TARGET == "e-ai-brain-produce"

    doc = module.__doc__ or ""
    assert "plan" in doc and "execute" in doc
    assert "--no-backup" in doc

    # CLI exposes the two modes plus safety switches.
    content = script_path.read_text(encoding="utf-8")
    assert 'choices=("plan", "execute")' in content
    assert "--keep-product-code" in content
    assert "--feedback-target-product" in content
    assert "--no-backup" in content


def test_cleanup_sql_keeps_task_center_and_system_tables_and_guards_triggers():
    sql_path = REPO_ROOT / "scripts" / "sql" / "cleanup_nonkeep_products.sql"
    content = sql_path.read_text(encoding="utf-8")

    # No DELETE against Task Center / System Management tables.
    protected = (
        "users",
        "roles",
        "role_permissions",
        "role_menu_grants",
        "menu_resources",
        "permissions",
        "system_settings",
        "model_gateway_configs",
        "integration_plugins",
        "plugin_connections",
        "plugin_actions",
        "plugin_invocation_logs",
        "ai_agents",
        "ai_skills",
        "scheduled_jobs",
        "scheduled_job_runs",
    )
    for table in protected:
        assert f"DELETE FROM {table}" not in content, table

    # user_feedback rows are preserved via reassignment, never deleted.
    assert "DELETE FROM user_feedback" not in content
    assert "UPDATE user_feedback" in content

    # cleanup_config must be parameterised, not hard-coded product ids.
    assert "cleanup_config" in content
    assert "keep_product_codes" in content

    # Guard triggers are disabled and re-enabled in the same transaction.
    disabled = [
        line.split("ALTER TABLE ")[1].split(" DISABLE")[0]
        for line in content.splitlines()
        if line.startswith("ALTER TABLE ") and "DISABLE TRIGGER USER" in line
    ]
    enabled = [
        line.split("ALTER TABLE ")[1].split(" ENABLE")[0]
        for line in content.splitlines()
        if line.startswith("ALTER TABLE ") and "ENABLE TRIGGER USER" in line
    ]
    assert disabled
    assert disabled == enabled

    # Safety guard refuses when kept rows still reference delete sets.
    assert "cleanup_refused" in content


def test_cleanup_script_is_documented_in_deployment_runbook():
    runbook = (REPO_ROOT / "docs" / "05-runbooks" / "deployment.md").read_text(
        encoding="utf-8"
    )
    assert "cleanup_nonkeep_products.py" in runbook
    assert "scripts/sql/cleanup_nonkeep_products.sql" in runbook
