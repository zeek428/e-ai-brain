#!/usr/bin/env python3
"""Safely remove non-kept products and their delivery / asset / governance data.

Actions:
  plan     Dry-run: computes the full deletion set inside a transaction and prints
           per-table row counts, then rolls back. Nothing is modified.
  execute  Runs the same single-transaction cleanup and commits. Optionally creates
           a pg_dump backup first (enabled by default; pass --no-backup to skip).

Examples:
  python scripts/cleanup_nonkeep_products.py plan
  python scripts/cleanup_nonkeep_products.py execute --database-url postgresql://...
  python scripts/cleanup_nonkeep_products.py execute --keep-product-code ai-brain

Kept products default to E-AI-Brain-Produce / AI-BRAIN / zuiqingfeng. Task Center,
System Management and 用户洞察 (user_feedback) rows are preserved; feedback rows of
removed products are re-assigned to --feedback-target-product (default E-AI-Brain-Produce).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
SQL_PATH = REPO_ROOT / "scripts" / "sql" / "cleanup_nonkeep_products.sql"
DEFAULT_KEEP_PRODUCT_CODES = ("e-ai-brain-produce", "ai-brain", "zuiqingfeng")
DEFAULT_FEEDBACK_TARGET = "e-ai-brain-produce"


def _default_database_url() -> str:
    env_url = os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    return "postgresql://ai_brain:ai_brain_password@127.0.0.1:5432/ai_brain"


def _normalize_codes(codes: list[str]) -> list[str]:
    normalized: list[str] = []
    for code in codes:
        value = code.strip().lower()
        if value and value not in normalized:
            normalized.append(value)
    return normalized


def _create_backup(database_url: str, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"ai_brain_before_cleanup_{stamp}.dump"

    parsed = urlparse(database_url)
    db_name = parsed.path.lstrip("/") or "ai_brain"
    db_user = parsed.username or "ai_brain"

    pg_dump = _which("pg_dump")
    if pg_dump:
        cmd = [pg_dump, "--no-owner", "--no-privileges", "-Fc", "-f", str(target), database_url]
        completed = subprocess.run(cmd, capture_output=True, text=True)
        if completed.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {completed.stderr.strip()[:500]}")
        return target

    # Fallback for local Docker Compose stacks where pg_dump is not installed on the host.
    host = (parsed.hostname or "").lower()
    compose_exists = (REPO_ROOT / "docker-compose.yml").exists()
    if host in {"127.0.0.1", "localhost", "postgres"} and compose_exists:
        compose_file = REPO_ROOT / "docker-compose.yml"
        dump_cmd = [
            "docker", "compose", "-f", str(compose_file), "exec", "-T", "postgres",
            "pg_dump", "-U", db_user, "-d", db_name, "--no-owner", "--no-privileges", "-Fc",
        ]
        with target.open("wb") as handle:
            completed = subprocess.run(dump_cmd, stdout=handle, stderr=subprocess.PIPE)
        if completed.returncode == 0 and target.stat().st_size > 0:
            return target
        target.unlink(missing_ok=True)
        raise RuntimeError(
            "pg_dump failed via docker compose: "
            + completed.stderr.decode("utf-8", "replace").strip()[:500]
        )

    raise RuntimeError(
        "pg_dump not found. Install PostgreSQL client tools or pass --no-backup explicitly."
    )


def _which(name: str) -> str | None:
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def run_cleanup(
    *,
    database_url: str,
    action: str,
    keep_product_codes: list[str],
    feedback_target_product: str,
    backup: bool,
    backup_dir: Path,
) -> dict[str, Any]:
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - dependency present in API venv
        raise SystemExit(
            "psycopg is required; run with apps/api/.venv/bin/python or `uv run python`."
        ) from exc

    sql_text = SQL_PATH.read_text(encoding="utf-8")
    result: dict[str, Any] = {
        "action": action,
        "mutates_state": action == "execute",
        "keep_product_codes": keep_product_codes,
        "feedback_target_product": feedback_target_product,
        "backup_path": None,
    }

    if action == "execute" and backup:
        backup_path = _create_backup(database_url, backup_dir)
        result["backup_path"] = str(backup_path)

    with psycopg.connect(database_url, autocommit=False) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TEMP TABLE IF NOT EXISTS cleanup_config (
                  keep_product_codes text[] NOT NULL,
                  feedback_target_product_code text NOT NULL
                )
                """
            )
            cursor.execute("DELETE FROM cleanup_config")
            cursor.execute(
                "INSERT INTO cleanup_config (keep_product_codes, feedback_target_product_code) "
                "VALUES (%s, %s)",
                (keep_product_codes, feedback_target_product),
            )
            cursor.execute(sql_text)
            cursor.execute(
                "SELECT area, action, row_count FROM cleanup_plan ORDER BY row_count DESC, area"
            )
            plan_rows = [
                {"area": row[0], "action": row[1], "row_count": int(row[2])}
                for row in cursor.fetchall()
            ]
            cursor.execute("SELECT id, code FROM cleanup_keep_products ORDER BY code")
            kept_products = [{"id": row[0], "code": row[1]} for row in cursor.fetchall()]
            cursor.execute("SELECT id FROM cleanup_feedback_target")
            feedback_target_id = cursor.fetchone()[0]

        if action == "execute":
            connection.commit()
            result["committed"] = True
        else:
            connection.rollback()
            result["committed"] = False

    result["kept_products"] = kept_products
    result["feedback_target_id"] = feedback_target_id
    result["plan"] = plan_rows
    result["summary"] = {
        "tables_with_changes": sum(1 for row in plan_rows if row["row_count"] > 0),
        "rows_deleted": sum(
            row["row_count"] for row in plan_rows if row["action"] == "delete"
        ),
        "rows_reassigned": sum(
            row["row_count"]
            for row in plan_rows
            if row["action"] == "reassign_product_and_clear_requirement"
        ),
        "rows_detached": sum(
            row["row_count"] for row in plan_rows if row["action"] == "detach_product_only"
        ),
    }
    return result


def _print_human(result: dict[str, Any]) -> None:
    print(f"Action: {result['action']} (mutates_state={result['mutates_state']})")
    print("Kept products: " + ", ".join(
        f"{item['code']} ({item['id']})" for item in result["kept_products"]
    ))
    print(
        "Feedback target product: "
        f"{result['feedback_target_product']} ({result['feedback_target_id']})"
    )
    if result.get("backup_path"):
        print(f"Backup: {result['backup_path']}")
    print("Plan:")
    for row in result["plan"]:
        if row["row_count"] == 0:
            continue
        print(f"  {row['area']:45s} {row['action']:40s} {row['row_count']}")
    zero = [row["area"] for row in result["plan"] if row["row_count"] == 0]
    if zero:
        print("No-op areas: " + ", ".join(zero))
    print(
        "Summary: "
        f"tables={result['summary']['tables_with_changes']}, "
        f"delete={result['summary']['rows_deleted']}, "
        f"reassign={result['summary']['rows_reassigned']}, "
        f"detach={result['summary']['rows_detached']}, "
        f"committed={result['committed']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("action", choices=("plan", "execute"), nargs="?", default="plan")
    parser.add_argument(
        "--database-url",
        default=_default_database_url(),
        help="PostgreSQL URL (default: $DATABASE_URL or local compose default)",
    )
    parser.add_argument(
        "--keep-product-code",
        action="append",
        default=None,
        help=(
            "Product code to keep; repeatable. "
            "Defaults to E-AI-Brain-Produce, AI-BRAIN, zuiqingfeng."
        ),
    )
    parser.add_argument(
        "--feedback-target-product",
        default=DEFAULT_FEEDBACK_TARGET,
        help="Product code that receives user_feedback rows from removed products",
    )
    parser.add_argument("--no-backup", action="store_true", help="Skip pg_dump before execute")
    parser.add_argument(
        "--backup-dir",
        default=str(REPO_ROOT / "backups"),
        help="Directory where the pre-cleanup pg_dump is written",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args(argv)

    codes = _normalize_codes(args.keep_product_code or list(DEFAULT_KEEP_PRODUCT_CODES))
    if not codes:
        parser.error("--keep-product-code must include at least one non-empty product code")

    try:
        result = run_cleanup(
            database_url=args.database_url,
            action=args.action,
            keep_product_codes=codes,
            feedback_target_product=args.feedback_target_product.strip().lower(),
            backup=not args.no_backup,
            backup_dir=Path(args.backup_dir).expanduser(),
        )
    except SystemExit:
        raise
    except Exception as exc:  # surface refusal/DB errors with a non-zero exit
        message = str(exc)
        if args.json:
            print(json.dumps({"error": message, "action": args.action}, ensure_ascii=False))
        else:
            print(f"ERROR: {message}", file=sys.stderr)
        return 2 if "cleanup_refused" in message else 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_human(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
