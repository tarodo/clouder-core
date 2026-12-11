"""The analysis claim walk reads covering indexes, never the fat tables (2026-12 outage)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path("alembic/versions/20261211_50_analysis_claim_indexes.py")


def _load():
    spec = importlib.util.spec_from_file_location("mig50", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_follows_audio_embeddings() -> None:
    mig = _load()
    assert mig.revision == "20261211_50"
    assert mig.down_revision == "20261101_49"


def test_every_probe_of_the_walk_is_covered() -> None:
    src = _PATH.read_text()
    # The walk order, so it stops after `limit` instead of sorting the catalog.
    assert '"ix_clouder_tracks_by_release"' in src
    assert 'sa.text("publish_date DESC NULLS LAST"), sa.text("created_at DESC"), "id"' in src
    assert 'postgresql_include=["length_ms"]' in src
    # The ytmusic video, without the 395 MB payload heap.
    assert '"ix_vendor_track_map_ytmusic"' in src
    assert 'postgresql_include=["vendor_track_id"]' in src
    assert "vendor = 'ytmusic'" in src
    # The lease check, without the result jsonb heap.
    assert '"ix_track_analyses_claim"' in src
    assert 'postgresql_include=["status", "leased_until", "lease_id"]' in src
