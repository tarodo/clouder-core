"""Lambda handler that executes Alembic migrations and the Aurora → RDS clone (ADR-0032)."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import psycopg
from alembic import command
from alembic.config import Config
from pydantic import ValidationError as PydanticValidationError

from . import db_clone
from .logging_utils import log_event
from .schemas import MigrationCommand, validation_error_message
from .settings import get_migration_settings


def lambda_handler(event: Mapping[str, Any] | None, context: Any) -> dict[str, Any]:
    del context
    payload = event if isinstance(event, Mapping) else {}
    try:
        command_payload = MigrationCommand.model_validate(payload)
    except PydanticValidationError as exc:
        return {
            "status": "error",
            "message": validation_error_message(exc),
            "action": str(payload.get("action", "")).strip().lower(),
        }
    action = command_payload.action

    if action != "upgrade" and _db_backend() == "postgres":
        # RDS is live by then: a clone would wipe it.
        return {
            "status": "error",
            "action": action,
            "message": "clone refused: DB_BACKEND=postgres, RDS is live",
        }

    started_at = datetime.now(UTC)
    log_event("INFO", "migration_started", status_code=200, error_code="", phase=action)

    result: dict[str, Any]
    if action == "upgrade":
        _run_alembic(_build_alembic_database_url(), command_payload.revision)
        result = {"revision": command_payload.revision}
    else:
        source_dsn, target_dsn = _aurora_dsn(), _rds_dsn()

        def source() -> psycopg.Connection[Any]:
            return psycopg.connect(source_dsn)

        def target() -> psycopg.Connection[Any]:
            return psycopg.connect(target_dsn)

        if action == "clone_prepare":
            result = db_clone.prepare(
                source, target, lambda: _run_alembic(_sqlalchemy_url(target_dsn), "head")
            )
        elif action == "clone_table":
            result = db_clone.copy_table(source, target, str(command_payload.table))
        else:
            result = db_clone.finish(source, target)

    finished_at = datetime.now(UTC)
    duration_ms = int((finished_at - started_at).total_seconds() * 1000)
    log_event("INFO", "migration_completed", status_code=200, duration_ms=duration_ms, phase=action)

    return {
        "status": "ok",
        "action": action,
        **result,
        "started_at": started_at.isoformat().replace("+00:00", "Z"),
        "finished_at": finished_at.isoformat().replace("+00:00", "Z"),
        "duration_ms": duration_ms,
    }


def _db_backend() -> str:
    return get_migration_settings().db_backend.strip().lower()


def _run_alembic(url: str, revision: str) -> None:
    root_dir = Path(__file__).resolve().parent.parent
    alembic_ini_path = root_dir / "alembic.ini"
    script_location = root_dir / "db_migrations"
    if not alembic_ini_path.exists() or not script_location.exists():
        raise RuntimeError("Alembic files are missing from Lambda artifact")

    config = Config(str(alembic_ini_path))
    config.set_main_option("script_location", str(script_location))
    # Set per call and popped after: a warm container never reuses another action's target.
    os.environ["ALEMBIC_DATABASE_URL"] = url
    try:
        command.upgrade(config, revision)
    finally:
        os.environ.pop("ALEMBIC_DATABASE_URL", None)


def _rds_client():
    import boto3

    return boto3.client("rds")


def _sqlalchemy_url(dsn: str) -> str:
    return dsn.replace("postgresql://", "postgresql+psycopg://", 1)


def _dsn(user: str, password: str, host: str, port: int, database: str) -> str:
    return (
        f"postgresql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{database}?sslmode=require"
    )


def _build_alembic_database_url() -> str:
    """The `upgrade` target: RDS once DB_BACKEND=postgres, Aurora until then."""
    return _sqlalchemy_url(_rds_dsn() if _db_backend() == "postgres" else _aurora_dsn())


def _iam_dsn(host: str, port: int, database: str) -> str:
    username = get_migration_settings().aurora_db_user.strip()
    if not username:
        raise RuntimeError("AURORA_DB_USER is required for IAM auth")
    token = _rds_client().generate_db_auth_token(DBHostname=host, Port=port, DBUsername=username)
    return _dsn(username, token, host, port, database)


def _rds_dsn() -> str:
    """RDS as AURORA_DB_USER (clouder_migrator) through IAM, whatever AURORA_AUTH_MODE says."""
    settings = get_migration_settings()
    if not settings.db_host.strip():
        raise RuntimeError("DB_HOST is required for the RDS target")
    return _iam_dsn(settings.db_host.strip(), settings.db_port, settings.db_name)


def _aurora_dsn() -> str:
    settings = get_migration_settings()
    host, port, database = (
        settings.aurora_writer_endpoint,
        settings.aurora_port,
        settings.aurora_database,
    )
    if settings.aurora_auth_mode.strip().lower() == "iam":
        return _iam_dsn(host, port, database)

    if not settings.aurora_secret_arn.strip():
        raise RuntimeError("AURORA_SECRET_ARN is required when AURORA_AUTH_MODE=password")

    secret = _read_secret(settings.aurora_secret_arn)
    username = str(secret.get("username", "")).strip()
    password = str(secret.get("password", "")).strip()
    if not username or not password:
        raise RuntimeError("username/password are missing in Aurora secret")
    return _dsn(username, password, host, port, database)


def _read_secret(secret_arn: str) -> dict[str, Any]:
    import boto3

    client = boto3.client("secretsmanager")
    response = client.get_secret_value(SecretId=secret_arn)
    secret_value = response.get("SecretString")
    if not isinstance(secret_value, str) or not secret_value.strip():
        raise RuntimeError("Aurora secret is empty")

    try:
        parsed = json.loads(secret_value)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Aurora secret payload is not valid JSON") from exc

    if not isinstance(parsed, dict):
        raise RuntimeError("Aurora secret payload must be a JSON object")
    return parsed
