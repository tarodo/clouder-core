"""PgClient against real Postgres: Data API value forms, parameter typing,
transaction visibility, reconnect and pool reuse (ADR-0032)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from collector.pg_client import PgClient


@pytest.fixture
def dsn() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    return url


@pytest.fixture
def client(dsn: str) -> PgClient:
    return PgClient(dsn)


@pytest.fixture
def table(client: PgClient):
    name = f"pg_client_test_{uuid.uuid4().hex[:8]}"
    client.execute(f"CREATE TABLE {name} (id int)")
    yield name
    client.execute(f"DROP TABLE {name}")


def _kill(dsn: str, pid: int) -> None:
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute("SELECT pg_terminate_backend(%s, 5000)", [pid])


def _pid(client: PgClient, transaction_id: str | None = None) -> int:
    return client.execute("SELECT pg_backend_pid() AS pid", transaction_id=transaction_id)[0]["pid"]


def test_results_take_the_data_api_forms(client: PgClient) -> None:
    row = client.execute(
        r"""
        SELECT '2026-01-02 03:04:05'::timestamptz AS ts,
               '2026-01-02 03:04:05.1'::timestamp AS f1,
               '2026-01-02 03:04:05.12'::timestamp AS f2,
               '2026-01-02 03:04:05.5'::timestamp AS f5,
               '2026-01-02 03:04:05.1234'::timestamp AS f4,
               '2026-01-02 03:04:05.12345'::timestamp AS f45,
               '2026-01-02 03:04:05.000001'::timestamp AS f6,
               '2026-07-02 03:04:05+03'::timestamptz AS tz_offset,
               '10:11:12'::time AS t0,
               '10:11:12.123456'::time AS t6,
               '2026-01-02'::date AS d,
               1.50::numeric AS n, 3::numeric AS n3, 0::numeric AS n0,
               '{"a": 1}'::json AS j, '{"a":1}'::jsonb AS jb,
               'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid AS u,
               1::int2 AS i2, 2::int4 AS i4, 3::int8 AS i8,
               0.1::float4 AS f4f, 0.25::float8 AS f8, true AS b,
               '\x0102'::bytea AS by, 'x'::text AS tx, 'v'::varchar AS vc,
               'c'::char(3) AS bp, NULL::text AS nul,
               ARRAY['2026-01-02 03:04:05.1+00'::timestamptz, NULL] AS a_tz,
               ARRAY[1.50::numeric] AS a_num,
               ARRAY['a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'::uuid] AS a_uuid,
               ARRAY['2026-01-02'::date] AS a_date,
               ARRAY[1, 2] AS a_int, ARRAY['a', 'b'] AS a_text,
               '[1,2,3]'::vector AS v,
               1 AS dup, 2 AS dup
        """
    )[0]
    assert row == {
        "ts": "2026-01-02 03:04:05",
        "f1": "2026-01-02 03:04:05.100",
        "f2": "2026-01-02 03:04:05.120",
        "f5": "2026-01-02 03:04:05.500",
        "f4": "2026-01-02 03:04:05.123400",
        "f45": "2026-01-02 03:04:05.123450",
        "f6": "2026-01-02 03:04:05.000001",
        "tz_offset": "2026-07-02 00:04:05",
        "t0": "10:11:12",
        "t6": "10:11:12.123456",
        "d": "2026-01-02",
        "n": "1.50",
        "n3": "3",
        "n0": "0",
        "j": '{"a": 1}',
        "jb": '{"a": 1}',
        "u": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
        "i2": 1,
        "i4": 2,
        "i8": 3,
        "f4f": 0.1,
        "f8": 0.25,
        "b": True,
        "by": b"\x01\x02",
        "tx": "x",
        "vc": "v",
        "bp": "c  ",
        "nul": None,
        "a_tz": ["2026-01-02 03:04:05.100", None],
        "a_num": ["1.50"],
        "a_uuid": ["a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"],
        "a_date": ["2026-01-02"],
        "a_int": [1, 2],
        "a_text": ["a", "b"],
        "v": "[1,2,3]",
        "dup": 2,
    }


def test_params_bind_like_the_data_api(client: PgClient) -> None:
    aware = datetime(2026, 7, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=3)))
    row = client.execute(
        "SELECT :ts AS ts, pg_typeof(:ts)::text AS ts_type, pg_typeof(:s)::text AS s_type,"
        " :s = 'v'::varchar AS s_eq, pg_typeof(:n)::text AS n_type,"
        " pg_typeof(:d)::text AS d_type, :d::text AS d_text, (:d)->>'k' AS d_k,"
        " '100%' AS pct",
        {"ts": aware, "s": "v", "n": 1, "d": {"k": "é"}},
    )[0]
    assert row == {
        "ts": "2026-07-02 00:04:05",
        "ts_type": "timestamp without time zone",
        "s_type": "character varying",
        "s_eq": True,
        "n_type": "bigint",
        "d_type": "json",
        "d_text": '{"k":"é"}',
        "d_k": "é",
        "pct": "100%",
    }


def test_transaction_visibility_commit_and_rollback(client: PgClient, table: str) -> None:
    count = f"SELECT count(*) AS n FROM {table}"
    tx = client.begin_transaction()
    client.execute(f"INSERT INTO {table} VALUES (:id)", {"id": 1}, transaction_id=tx)
    assert client.execute(count) == [{"n": 0}]
    assert client.execute(count, transaction_id=tx) == [{"n": 1}]
    client.commit_transaction(tx)
    assert client.execute(count) == [{"n": 1}]

    tx = client.begin_transaction()
    client.batch_execute(f"INSERT INTO {table} VALUES (:id)", [{"id": 2}, {"id": 3}], tx)
    client.rollback_transaction(tx)
    assert client.execute(count) == [{"n": 1}]
    with pytest.raises(KeyError):
        client.commit_transaction(tx)

    with pytest.raises(RuntimeError), client.transaction() as tx:
        client.execute(f"INSERT INTO {table} VALUES (4)", transaction_id=tx)
        raise RuntimeError
    assert client.execute(count) == [{"n": 1}]

    tx = client.begin_transaction()
    client.execute(f"INSERT INTO {table} VALUES (5)", transaction_id=tx)
    with pytest.raises(psycopg.errors.DivisionByZero):
        client.execute("SELECT 1 / 0", transaction_id=tx)
    with pytest.raises(psycopg.errors.InFailedSqlTransaction):
        client.commit_transaction(tx)
    assert client.execute(count) == [{"n": 1}]


def test_reconnects_after_the_shared_connection_is_killed(client: PgClient, dsn: str) -> None:
    pid = _pid(client)
    _kill(dsn, pid)
    assert _pid(client) != pid


def test_pool_reuses_a_connection_and_replaces_a_dead_one(client: PgClient, dsn: str) -> None:
    tx = client.begin_transaction()
    pid = _pid(client, tx)
    client.commit_transaction(tx)
    tx = client.begin_transaction()
    assert _pid(client, tx) == pid
    client.rollback_transaction(tx)

    _kill(dsn, pid)
    tx = client.begin_transaction()
    assert _pid(client, tx) != pid
    client.rollback_transaction(tx)


def test_session_mirrors_the_data_api_limits(client: PgClient) -> None:
    row = client.execute(
        "SELECT current_setting('statement_timeout') AS st, current_setting('TimeZone') AS tz"
    )[0]
    assert row == {"st": "45s", "tz": "UTC"}
