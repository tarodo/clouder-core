from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from collector.settings import get_api_settings, reset_settings_cache


def test_api_settings_require_raw_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAW_BUCKET_NAME", raising=False)
    reset_settings_cache()

    with pytest.raises(ValidationError):
        get_api_settings()

    reset_settings_cache()


def test_spotify_credentials_resolved_from_secret_arn(monkeypatch):
    """Spotify creds stored as JSON {client_id, client_secret} in Secrets Manager."""
    from collector import settings as s

    def fake_fetch(arn: str) -> str:
        assert "spotify" in arn.lower() or "SpotifyCreds" in arn
        return json.dumps({"client_id": "cid", "client_secret": "csecret"})

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv(
        "SPOTIFY_CREDENTIALS_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:123:secret:SpotifyCreds-xyz",
    )
    monkeypatch.setattr(s, "_fetch_secret_string", fake_fetch)
    if hasattr(s, "reset_settings_cache"):
        s.reset_settings_cache()
    if hasattr(s, "_fetch_secret_string") and hasattr(s._fetch_secret_string, "cache_clear"):
        s._fetch_secret_string.cache_clear()

    settings = s.get_spotify_worker_settings()
    assert settings.spotify_client_id == "cid"
    assert settings.spotify_client_secret == "csecret"

    s.reset_settings_cache()


def test_spotify_malformed_json_raises_clear_error(monkeypatch):
    from collector import settings as s

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv(
        "SPOTIFY_CREDENTIALS_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:123:secret:SpotifyCreds-xyz",
    )
    monkeypatch.setattr(s, "_fetch_secret_string", lambda _arn: "not json at all")
    if hasattr(s, "reset_settings_cache"):
        s.reset_settings_cache()

    with pytest.raises(RuntimeError, match="not valid JSON"):
        s.get_spotify_worker_settings()

    s.reset_settings_cache()


def test_spotify_json_must_be_object(monkeypatch):
    from collector import settings as s

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv(
        "SPOTIFY_CREDENTIALS_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:123:secret:SpotifyCreds-xyz",
    )
    monkeypatch.setattr(s, "_fetch_secret_string", lambda _arn: '["not", "an", "object"]')
    if hasattr(s, "reset_settings_cache"):
        s.reset_settings_cache()

    with pytest.raises(RuntimeError, match="must be an object"):
        s.get_spotify_worker_settings()

    s.reset_settings_cache()


def test_spotify_creds_from_ssm(monkeypatch):
    from collector import secrets
    from collector import settings as s

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID_SSM_PARAMETER", "/clouder/spotify/client_id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_SSM_PARAMETER", "/clouder/spotify/client_secret")

    def fake_ssm(name: str) -> str:
        return {
            "/clouder/spotify/client_id": "cid-ssm",
            "/clouder/spotify/client_secret": "csecret-ssm",
        }[name]

    monkeypatch.setattr(secrets, "_fetch_ssm_parameter", fake_ssm)
    s.reset_settings_cache()

    settings = s.get_spotify_worker_settings()
    assert settings.spotify_client_id == "cid-ssm"
    assert settings.spotify_client_secret == "csecret-ssm"

    s.reset_settings_cache()


def test_spotify_ssm_wins_over_secrets_manager(monkeypatch):
    from collector import secrets
    from collector import settings as s

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID_SSM_PARAMETER", "/clouder/spotify/client_id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_SSM_PARAMETER", "/clouder/spotify/client_secret")
    monkeypatch.setenv(
        "SPOTIFY_CREDENTIALS_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:123:secret:s-abc",
    )

    def fake_ssm(name: str) -> str:
        return {
            "/clouder/spotify/client_id": "cid-ssm",
            "/clouder/spotify/client_secret": "csecret-ssm",
        }[name]

    def must_not_call(_arn: str) -> str:
        raise AssertionError("should not fall back to Secrets Manager when SSM set")

    monkeypatch.setattr(secrets, "_fetch_ssm_parameter", fake_ssm)
    monkeypatch.setattr(s, "_fetch_secret_string", must_not_call)
    s.reset_settings_cache()

    settings = s.get_spotify_worker_settings()
    assert settings.spotify_client_id == "cid-ssm"
    assert settings.spotify_client_secret == "csecret-ssm"

    s.reset_settings_cache()


def test_spotify_partial_ssm_falls_through_to_secrets_manager(monkeypatch):
    """Only one SSM env set → SSM branch is skipped, SM JSON path runs."""
    import json as _json

    from collector import secrets
    from collector import settings as s

    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("RAW_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID_SSM_PARAMETER", "/clouder/spotify/client_id")
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET_SSM_PARAMETER", raising=False)
    monkeypatch.setenv(
        "SPOTIFY_CREDENTIALS_SECRET_ARN",
        "arn:aws:secretsmanager:us-east-1:123:secret:s-abc",
    )

    def must_not_call_ssm(_name: str) -> str:
        raise AssertionError("should not fetch SSM when only one name is set")

    def fake_sm(_arn: str) -> str:
        return _json.dumps({"client_id": "cid-sm", "client_secret": "csecret-sm"})

    monkeypatch.setattr(secrets, "_fetch_ssm_parameter", must_not_call_ssm)
    monkeypatch.setattr(s, "_fetch_secret_string", fake_sm)
    s.reset_settings_cache()

    settings = s.get_spotify_worker_settings()
    assert settings.spotify_client_id == "cid-sm"
    assert settings.spotify_client_secret == "csecret-sm"

    s.reset_settings_cache()


def test_spotify_worker_metadata_fallback_defaults(monkeypatch):
    from collector import settings as s

    monkeypatch.setenv("RAW_BUCKET_NAME", "x")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cid")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "csecret")
    monkeypatch.delenv("SPOTIFY_METADATA_FALLBACK_ENABLED", raising=False)
    monkeypatch.delenv("SPOTIFY_FUZZY_TITLE_MIN", raising=False)
    monkeypatch.delenv("SPOTIFY_FUZZY_ARTIST_MIN", raising=False)
    monkeypatch.delenv("SPOTIFY_FUZZY_DURATION_TOLERANCE_MS", raising=False)
    s.reset_settings_cache()

    settings = s.get_spotify_worker_settings()
    assert settings.metadata_fallback_enabled is False
    assert settings.metadata_fallback_title_min == 0.90
    assert settings.metadata_fallback_artist_min == 0.85
    assert settings.metadata_fallback_duration_tolerance_ms == 3000

    s.reset_settings_cache()


def test_spotify_worker_metadata_fallback_overrides(monkeypatch):
    from collector import settings as s

    monkeypatch.setenv("RAW_BUCKET_NAME", "x")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cid")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("SPOTIFY_METADATA_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("SPOTIFY_FUZZY_TITLE_MIN", "0.95")
    monkeypatch.setenv("SPOTIFY_FUZZY_ARTIST_MIN", "0.90")
    monkeypatch.setenv("SPOTIFY_FUZZY_DURATION_TOLERANCE_MS", "5000")
    s.reset_settings_cache()

    settings = s.get_spotify_worker_settings()
    assert settings.metadata_fallback_enabled is True
    assert settings.metadata_fallback_title_min == 0.95
    assert settings.metadata_fallback_artist_min == 0.90
    assert settings.metadata_fallback_duration_tolerance_ms == 5000

    s.reset_settings_cache()


def test_db_gate_needs_no_aurora_arns_on_rds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aurora is gone (ADR-0032): DB call sites gate on is_configured, so RDS must pass it bare."""
    from collector.settings import DataApiSettings

    for name in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DB_BACKEND", "postgres")
    assert DataApiSettings().is_configured
    monkeypatch.setenv("DB_BACKEND", "data_api")
    assert not DataApiSettings().is_configured
