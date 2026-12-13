"""A triage block can't end after the style's last ingested day; GET /styles shows that day."""

from __future__ import annotations

from datetime import date

import pytest

from collector.curation import ValidationError
from collector.curation.triage_repository import TriageRepository
from collector.user_deletion import delete_user
from collector.user_styles.repository import UserStylesRepository


@pytest.fixture
def world(pg):
    for sql in [
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st', 'S', 's', now(), now()), ('fresh', 'F', 'f', now(), now())",
        "INSERT INTO identity_map (source, entity_type, external_id, clouder_entity_type,"
        " clouder_id, match_type, confidence, first_seen_at, last_seen_at) VALUES"
        " ('beatport', 'style', '5', 'style', 'st', 'auto_create', 0.6, now(), now())",
        # The failed run's later week doesn't count.
        "INSERT INTO ingest_runs (run_id, source, style_id, raw_s3_key, status, started_at,"
        " period_end) VALUES ('r1', 'beatport', 5, 'k', 'COMPLETED', now(), '2026-10-02'),"
        " ('r2', 'beatport', 5, 'k', 'FAILED', now(), '2026-10-09')",
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())",
    ]:
        pg.execute(sql)
    yield pg
    delete_user(pg, "u1")


def _create(pg, style_id: str, date_to: date):
    return TriageRepository(pg).create_block(
        user_id="u1",
        style_id=style_id,
        name="W",
        date_from=date(2026, 9, 26),
        date_to=date_to,
    )


def test_styles_carry_the_last_completed_day(world) -> None:
    rows = UserStylesRepository(world).list_all(limit=10, offset=0)
    got = {r["id"]: r["ingested_to"] and str(r["ingested_to"]) for r in rows}
    assert got == {"st": "2026-10-02", "fresh": None}


def test_block_may_end_on_the_last_day(world) -> None:
    assert _create(world, "st", date(2026, 10, 2)).id


def test_block_ending_after_the_last_day_is_rejected(world) -> None:
    with pytest.raises(ValidationError, match="2026-10-02"):
        _create(world, "st", date(2026, 10, 3))


def test_never_ingested_style_has_no_bound(world) -> None:
    assert _create(world, "fresh", date(2030, 1, 1)).id
