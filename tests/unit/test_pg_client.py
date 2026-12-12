from __future__ import annotations

import pytest

from collector import data_api
from collector.data_api import DataAPIClient, create_default_data_api_client
from collector.pg_client import PgClient, _fraction


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-01-02 03:04:05", "2026-01-02 03:04:05"),
        ("2026-01-02 03:04:05.1", "2026-01-02 03:04:05.100"),
        ("2026-01-02 03:04:05.12", "2026-01-02 03:04:05.120"),
        ("2026-01-02 03:04:05.123", "2026-01-02 03:04:05.123"),
        ("2026-01-02 03:04:05.1234", "2026-01-02 03:04:05.123400"),
        ("2026-01-02 03:04:05.12345", "2026-01-02 03:04:05.123450"),
        ("2026-01-02 03:04:05.000001", "2026-01-02 03:04:05.000001"),
        ("10:11:12.5", "10:11:12.500"),
    ],
)
def test_fraction_matches_the_data_api(text: str, expected: str) -> None:
    assert _fraction(text) == expected


def test_factory_defaults_to_the_data_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_BACKEND", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    client = create_default_data_api_client("arn", "secret", "db")
    assert type(client) is DataAPIClient


def test_factory_returns_one_pg_client_for_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_BACKEND", "postgres")
    data_api._pg_client.cache_clear()
    try:
        client = create_default_data_api_client("arn", "secret", "db")
        assert isinstance(client, PgClient)
        assert create_default_data_api_client("arn", "secret", "db") is client
    finally:
        data_api._pg_client.cache_clear()
