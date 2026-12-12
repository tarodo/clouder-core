"""Migration Lambda: action validation, the clone dispatch and the upgrade target (ADR-0032)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock

import pytest

from collector import migration_handler as mh
from collector import settings as s
from collector.schemas import MigrationCommand


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("AURORA_WRITER_ENDPOINT", "aurora.example")
    monkeypatch.setenv("AURORA_DATABASE", "clouder")
    monkeypatch.setenv("AURORA_AUTH_MODE", "iam")
    monkeypatch.setenv("AURORA_DB_USER", "clouder_migrator")
    monkeypatch.setenv("DB_HOST", "rds.example")
    monkeypatch.delenv("DB_BACKEND", raising=False)
    s.reset_settings_cache()
    yield
    s.reset_settings_cache()


def test_command_defaults_to_upgrade_head() -> None:
    cmd = MigrationCommand.model_validate({})
    assert (cmd.action, cmd.revision, cmd.table) == ("upgrade", "head", None)


def test_command_accepts_clone_actions() -> None:
    cmd = MigrationCommand.model_validate({"action": " Clone_Table ", "table": " users "})
    assert (cmd.action, cmd.table) == ("clone_table", "users")
    assert MigrationCommand.model_validate({"action": "clone_finish"}).action == "clone_finish"


@pytest.mark.parametrize(
    "payload",
    [{"action": "downgrade"}, {"action": "clone_table"}, {"action": "clone_table", "table": " "}],
)
def test_handler_rejects_bad_commands(payload) -> None:
    out = mh.lambda_handler(payload, None)
    assert out["status"] == "error"


@pytest.mark.parametrize("action", ["clone_prepare", "clone_table", "clone_finish"])
def test_clone_refused_once_rds_is_live(monkeypatch, action) -> None:
    monkeypatch.setenv("DB_BACKEND", "postgres")
    s.reset_settings_cache()
    monkeypatch.setattr(mh, "_rds_client", MagicMock(side_effect=AssertionError("no AWS")))
    out = mh.lambda_handler({"action": action, "table": "users"}, None)
    assert out["status"] == "error"
    assert "DB_BACKEND=postgres" in out["message"]


def test_clone_dispatch(monkeypatch) -> None:
    monkeypatch.setattr(mh, "_aurora_dsn", lambda: "postgresql://u:a@aurora/clouder")
    monkeypatch.setattr(mh, "_rds_dsn", lambda: "postgresql://u:r@rds/clouder")
    calls: list = []
    monkeypatch.setattr(mh, "_run_alembic", lambda url, rev: calls.append(("alembic", url, rev)))

    def prepare(source, target, migrate):
        migrate()
        return {"tables": [{"table": "users", "bytes": 1}]}

    monkeypatch.setattr(mh.db_clone, "prepare", prepare)
    monkeypatch.setattr(
        mh.db_clone, "copy_table", lambda src, dst, t: {"table": t, "rows": 3, "seconds": 0.1}
    )
    monkeypatch.setattr(
        mh.db_clone, "finish", lambda src, dst: {"status": "mismatch", "mismatches": ["users"]}
    )

    out = mh.lambda_handler({"action": "clone_prepare"}, None)
    assert (out["status"], out["action"], out["tables"]) == (
        "ok",
        "clone_prepare",
        [{"table": "users", "bytes": 1}],
    )
    assert calls == [("alembic", "postgresql+psycopg://u:r@rds/clouder", "head")]

    out = mh.lambda_handler({"action": "clone_table", "table": "users"}, None)
    assert (out["status"], out["table"], out["rows"]) == ("ok", "users", 3)
    assert "duration_ms" in out

    out = mh.lambda_handler({"action": "clone_finish"}, None)
    assert (out["status"], out["mismatches"]) == ("mismatch", ["users"])


def test_upgrade_targets_rds_when_backend_is_postgres(monkeypatch) -> None:
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("AURORA_AUTH_MODE", "password")  # RDS is IAM whatever Aurora uses
    s.reset_settings_cache()
    rds = MagicMock()
    rds.generate_db_auth_token.return_value = "tok/en=="
    monkeypatch.setattr(mh, "_rds_client", lambda: rds)

    url = mh._build_alembic_database_url()

    assert url == (
        "postgresql+psycopg://clouder_migrator:tok%2Fen%3D%3D@rds.example:5432/clouder"
        "?sslmode=require"
    )
    rds.generate_db_auth_token.assert_called_once_with(
        DBHostname="rds.example", Port=5432, DBUsername="clouder_migrator"
    )


def test_upgrade_targets_aurora_by_default(monkeypatch) -> None:
    rds = MagicMock()
    rds.generate_db_auth_token.return_value = "tok"
    monkeypatch.setattr(mh, "_rds_client", lambda: rds)
    assert "@aurora.example:5432/clouder" in mh._build_alembic_database_url()


def test_run_alembic_never_leaves_the_url_behind(monkeypatch, tmp_path) -> None:
    (tmp_path / "alembic.ini").write_text("[alembic]\n")
    (tmp_path / "db_migrations").mkdir()
    monkeypatch.setattr(mh, "__file__", str(tmp_path / "collector" / "migration_handler.py"))
    monkeypatch.delenv("ALEMBIC_DATABASE_URL", raising=False)
    seen: list = []

    def upgrade(config, revision):
        seen.append(os.environ["ALEMBIC_DATABASE_URL"])
        raise RuntimeError("migration failed")

    monkeypatch.setattr(mh.command, "upgrade", upgrade)
    with pytest.raises(RuntimeError, match="migration failed"):
        mh._run_alembic("postgresql+psycopg://x@rds/clouder", "head")
    assert seen == ["postgresql+psycopg://x@rds/clouder"]
    assert "ALEMBIC_DATABASE_URL" not in os.environ
