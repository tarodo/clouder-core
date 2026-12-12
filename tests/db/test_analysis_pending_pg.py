"""clouder_tracks.analysis_pending follows every write to track_analyses / vendor_track_map,
and the claim walks only the pending tracks (migration 52; 2026-12 Aurora I/O outage)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from collector.repositories import ClouderRepository
from collector.schemas import PENDING_ANALYZERS

T0 = datetime(2026, 12, 12, 3, tzinfo=UTC)
L1 = "11111111-1111-1111-1111-111111111111"
L2 = "22222222-2222-2222-2222-222222222222"
SET = sorted(PENDING_ANALYZERS)


def _track(pg, tid: str, created: datetime, *, ytmusic: bool = True) -> None:
    pg.execute(
        "INSERT INTO clouder_tracks (id, title, normalized_title, style_id, length_ms,"
        " created_at, updated_at) VALUES (:id, :id, :id, 'st', 200000, :c, :c)",
        {"id": tid, "c": created},
    )
    if ytmusic:
        _match(pg, tid)


def _match(pg, tid: str) -> None:
    pg.execute(
        "INSERT INTO vendor_track_map (clouder_track_id, vendor, vendor_track_id, match_type,"
        " confidence, matched_at, payload) VALUES (:id, 'ytmusic', :v, 'fuzzy', 0.950, now(),"
        " CAST('{}' AS jsonb))",
        {"id": tid, "v": f"vid_{tid}"},
    )


def _pending(pg, tid: str) -> bool:
    return pg.execute("SELECT analysis_pending FROM clouder_tracks WHERE id = :t", {"t": tid})[0][
        "analysis_pending"
    ]


def _result(tid: str, analyzer: str, status: str = "ok") -> dict:
    return {
        "track_id": tid,
        "analyzer": analyzer,
        "version": "v1",
        "status": status,
        "result": {"ai_detected": False} if status == "ok" else None,
        "error": None if status == "ok" else "boom",
        "audio_sha256": "a" * 64,
        "video_id": f"vid_{tid}",
    }


@pytest.fixture
def repo(pg):
    pg.execute("TRUNCATE analysis_service_state")
    pg.execute(
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st', 'S', 's', now(), now())"
    )
    return ClouderRepository(pg)


def test_python_set_matches_the_sql_function(pg) -> None:
    (row,) = pg.execute("SELECT array_to_string(analysis_pending_analyzers(), ',') AS a")
    assert set(row["a"].split(",")) == PENDING_ANALYZERS


def test_flag_follows_match_lease_results_and_requeue(repo, pg) -> None:
    _track(pg, "t1", T0, ytmusic=False)
    assert not _pending(pg, "t1")  # nothing to analyse without a video
    _match(pg, "t1")
    assert _pending(pg, "t1")

    repo.claim_analysis(limit=5, analyzers=SET, lease_id=L1, now=T0)
    assert _pending(pg, "t1")  # a lease is not a result

    repo.record_analysis_results(
        lease_id=L1, items=[_result("t1", a) for a in SET if a != "light_profile"], now=T0
    )
    assert _pending(pg, "t1")  # light_profile still leased
    repo.record_analysis_results(
        lease_id=L1, items=[_result("t1", "light_profile", "failed")], now=T0
    )
    assert not _pending(pg, "t1")  # failed is final too

    repo.requeue_analysis(analyzer="ai_lofcz", scope="all", days=None, include_failed=False, now=T0)
    assert _pending(pg, "t1")

    pg.execute("DELETE FROM track_analyses WHERE track_id = 't1'")
    pg.execute("DELETE FROM vendor_track_map WHERE clouder_track_id = 't1'")
    assert not _pending(pg, "t1")


def test_other_analyzers_leave_the_flag_alone(repo, pg) -> None:
    _track(pg, "t1", T0)
    for a in SET:
        pg.execute(
            "INSERT INTO track_analyses (track_id, analyzer, status, created_at, updated_at)"
            " VALUES ('t1', :a, 'ok', now(), now())",
            {"a": a},
        )
    assert not _pending(pg, "t1")
    pg.execute(
        "INSERT INTO track_analyses (track_id, analyzer, status, created_at, updated_at)"
        " VALUES ('t1', 'waveform', 'ok', now(), now())"
    )
    assert not _pending(pg, "t1")


def test_claim_hands_out_pending_tracks_newest_first(repo, pg) -> None:
    for i, tid in enumerate(["old", "mid", "new"]):
        _track(pg, tid, T0 - timedelta(days=3 - i))
    _track(pg, "done", T0)  # newest, but finished: off the pending index
    repo.claim_analysis(limit=1, analyzers=SET, lease_id=L1, now=T0)
    repo.record_analysis_results(lease_id=L1, items=[_result("done", a) for a in SET], now=T0)
    assert not _pending(pg, "done")

    rows = repo.claim_analysis(limit=2, analyzers=SET, lease_id=L2, now=T0)
    assert [r["track_id"] for r in rows] == ["new", "mid"]
    assert rows[0]["analyzers"] == SET


def test_expired_lease_is_claimed_again(repo, pg) -> None:
    _track(pg, "t1", T0)
    repo.claim_analysis(limit=5, analyzers=SET, lease_id=L1, now=T0)
    assert repo.claim_analysis(limit=5, analyzers=SET, lease_id=L2, now=T0) == []
    later = T0 + timedelta(hours=2)
    again = repo.claim_analysis(limit=5, analyzers=SET, lease_id=L2, now=later)
    assert [r["track_id"] for r in again] == ["t1"]


def test_analyzer_outside_the_set_still_sees_finished_tracks(repo, pg) -> None:
    _track(pg, "t1", T0)
    repo.claim_analysis(limit=1, analyzers=SET, lease_id=L1, now=T0)
    repo.record_analysis_results(lease_id=L1, items=[_result("t1", a) for a in SET], now=T0)
    assert not _pending(pg, "t1")
    rows = repo.claim_analysis(limit=5, analyzers=["ai_detect"], lease_id=L2, now=T0)
    assert [r["track_id"] for r in rows] == ["t1"]
