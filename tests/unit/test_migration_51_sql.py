"""The track_analyses primary key carries the lease columns, so the claim probe is index-only."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path("alembic/versions/20261211_51_track_analyses_covering_pk.py")


def _load():
    spec = importlib.util.spec_from_file_location("mig51", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_follows_claim_indexes() -> None:
    mig = _load()
    assert mig.revision == "20261211_51"
    assert mig.down_revision == "20261211_50"


def _statements(step: str) -> list[str]:
    mig = _load()
    sql: list[str] = []
    mig.op = type("Op", (), {"execute": staticmethod(sql.append)})
    getattr(mig, step)()
    return sql


def test_primary_key_becomes_covering_and_the_twin_index_goes() -> None:
    assert _statements("upgrade") == [
        "CREATE UNIQUE INDEX pk_track_analyses_covering ON track_analyses"
        " (track_id, analyzer) INCLUDE (status, leased_until, lease_id)",
        "ALTER TABLE track_analyses DROP CONSTRAINT pk_track_analyses,"
        " ADD CONSTRAINT pk_track_analyses PRIMARY KEY USING INDEX pk_track_analyses_covering",
        "DROP INDEX ix_track_analyses_claim",
    ]


def test_downgrade_restores_the_plain_key_and_the_twin() -> None:
    sql = _statements("downgrade")
    assert sql[0].startswith("CREATE INDEX ix_track_analyses_claim ON track_analyses")
    assert "PRIMARY KEY USING INDEX pk_track_analyses_plain" in sql[-1]
