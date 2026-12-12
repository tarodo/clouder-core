"""Aurora → RDS clone (collector.db_clone) between two throwaway databases on the test server.

Rows must arrive exactly: no trigger recomputes analysis_pending, FK order does not matter,
generated columns are recomputed, sequences follow. Both databases are always dropped:
leftovers break test_agent_reader_role_pg.py (it drops a role that has grants in them).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from collector import db_clone

ROOT = Path(__file__).resolve().parents[2]
COMPARED = [
    "clouder_tracks",
    "vendor_track_map",
    "track_analyses",
    "clouder_labels",
    "audio_embeddings",
    "auto_ingest_attempts",
]
SEED = [
    "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
    " VALUES ('st', 'S', 's', now(), now())",
    "INSERT INTO clouder_tracks (id, title, normalized_title, style_id, length_ms, created_at,"
    " updated_at) VALUES ('t1', 'T1', 't1', 'st', 200000, now(), now()),"
    " ('t2', 'T2', 't2', 'st', 100000, now(), now())",
    # The triggers flag t1 pending (a ytmusic match, analyzers missing) ...
    "INSERT INTO vendor_track_map (clouder_track_id, vendor, vendor_track_id, match_type,"
    " confidence, matched_at, payload) VALUES ('t1', 'ytmusic', 'vid_t1', 'fuzzy', 0.950,"
    """ now(), '{"k": [1, 2], "s": "x"}')""",
    "INSERT INTO track_analyses (track_id, analyzer, status, version, result)"
    """ VALUES ('t1', 'ai_deezer', 'ok', 'v1', '{"ai_detected": false}')""",
    # ... and the clone must copy the opposite as is, never recompute it.
    "UPDATE clouder_tracks SET analysis_pending = (id = 't2')",
    "INSERT INTO clouder_labels (id, name, normalized_name, created_at, updated_at, ai_total,"
    " ai_checked, ai_tracks) VALUES ('l1', 'L', 'l', now(), now(), 10, 10, 6)",
    "INSERT INTO audio_embeddings (video_id, version, embedding)"
    " VALUES ('vid_t1', 'v1', array_fill(0.25::real, ARRAY[256])::vector)",
    "INSERT INTO auto_ingest_attempts (style_id, week_year, week_number, attempted_at, ok)"
    " SELECT 1, 2026, g, now(), true FROM generate_series(1, 3) g",
]


def _admin() -> psycopg.Connection:
    return psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)


def _migrate(dsn: str) -> None:
    config = Config()  # no ini file: alembic must not reconfigure the test run's logging
    config.set_main_option("script_location", str(ROOT / "alembic"))
    previous = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    try:
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = previous


@pytest.fixture
def dbs():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    suffix = uuid.uuid4().hex[:8]
    names = [f"clone_src_{suffix}", f"clone_dst_{suffix}"]
    try:
        with _admin() as admin:
            for name in names:
                admin.execute(f"CREATE DATABASE {name}")
        yield [urlsplit(url)._replace(path=f"/{name}").geturl() for name in names]
    finally:
        with _admin() as admin:
            for name in names:  # FORCE terminates the remaining connections first
                admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def _rows(dsn: str, sql: str) -> list[tuple]:
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql).fetchall()


def test_clone_copies_rows_exactly(dbs) -> None:
    src_dsn, dst_dsn = dbs
    _migrate(src_dsn)
    with psycopg.connect(src_dsn) as conn:
        for sql in SEED:
            conn.execute(sql)

    def source() -> psycopg.Connection:
        return psycopg.connect(src_dsn)

    def target() -> psycopg.Connection:
        return psycopg.connect(dst_dsn)

    prepared = db_clone.prepare(source, target, lambda: _migrate(dst_dsn))
    assert prepared["status"] == "ok"
    tables = [t["table"] for t in prepared["tables"]]
    assert set(COMPARED) <= set(tables) and "alembic_version" not in tables
    sizes = [t["bytes"] for t in prepared["tables"]]
    assert sizes == sorted(sizes, reverse=True)

    # Child before parent (no FK check), then the trigger-carrying child after its parent.
    first = ["track_analyses", "clouder_tracks", "vendor_track_map"]
    for table in first + [t for t in tables if t not in first]:
        out = db_clone.copy_table(source, target, table)
        assert out["status"] == "ok", out
    # A re-run replaces the rows, even on a table other rows reference.
    assert db_clone.copy_table(source, target, "clouder_tracks")["rows"] == 2

    finished = db_clone.finish(source, target)
    assert finished["status"] == "ok", finished["mismatches"]
    assert finished["tables"]["auto_ingest_attempts"] == [3, 3]
    assert finished["sequences"] >= 1

    for table in COMPARED:
        sql = f"SELECT * FROM {table} ORDER BY 1, 2"
        assert _rows(dst_dsn, sql) == _rows(src_dsn, sql), table
    pending = "SELECT id, analysis_pending FROM clouder_tracks ORDER BY id"
    assert _rows(dst_dsn, pending) == [("t1", False), ("t2", True)]
    seq = "SELECT last_value, is_called FROM auto_ingest_attempts_id_seq"
    assert _rows(dst_dsn, seq) == [(3, True)]
    # finish vacuumed: index-only scans need the visibility map.
    visible = "SELECT relpages > 0 AND relallvisible = relpages FROM pg_class WHERE relname = 'clouder_tracks'"
    assert _rows(dst_dsn, visible) == [(True,)]

    assert db_clone.copy_table(source, target, "alembic_version")["status"] == "error"
    assert db_clone.copy_table(source, target, 'users"; --')["status"] == "error"

    with psycopg.connect(src_dsn) as conn:
        conn.execute("ALTER TABLE clouder_styles ADD COLUMN extra int")
    out = db_clone.copy_table(source, target, "clouder_styles")
    assert out["status"] == "error" and "columns differ" in out["message"]

    with psycopg.connect(src_dsn) as conn:
        conn.execute("UPDATE alembic_version SET version_num = 'elsewhere'")
    out = db_clone.prepare(source, target, lambda: None)
    assert out["status"] == "error" and "deploy first" in out["message"]
