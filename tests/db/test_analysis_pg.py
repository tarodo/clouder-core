"""Audio analysis state on real PostgreSQL: claims with leases, results, status, requeue."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from pg_data_api import PgDataAPIClient

from collector.repositories import ClouderRepository
from collector.user_deletion import delete_user

T0 = datetime(2026, 10, 16, 3, tzinfo=UTC)
L1 = "11111111-1111-1111-1111-111111111111"
L2 = "22222222-2222-2222-2222-222222222222"


def _track(pg, tid: str, created: datetime, *, ytmusic: str | None = None) -> None:
    pg.execute(
        "INSERT INTO clouder_tracks (id, title, normalized_title, style_id, length_ms,"
        " created_at, updated_at) VALUES (:id, :id, :id, 'st', 200000, :c, :c)",
        {"id": tid, "c": created},
    )
    if ytmusic:
        pg.execute(
            "INSERT INTO vendor_track_map (clouder_track_id, vendor, vendor_track_id, match_type,"
            " confidence, matched_at, payload) VALUES (:id, 'ytmusic', :v, 'fuzzy', 0.950, now(),"
            " CAST('{}' AS jsonb))",
            {"id": tid, "v": ytmusic},
        )


@pytest.fixture
def repo(pg):
    pg.execute("TRUNCATE analysis_service_state")
    pg.execute(
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st', 'S', 's', now(), now())"
    )
    _track(pg, "old", T0 - timedelta(days=3), ytmusic="vid_old")
    _track(pg, "mid", T0 - timedelta(days=2), ytmusic="vid_mid")
    _track(pg, "new", T0 - timedelta(days=1), ytmusic="vid_new")
    _track(pg, "no-yt", T0, ytmusic=None)
    yield ClouderRepository(pg)
    delete_user(pg, "u1")


def _ok(track_id: str, *, ai: bool = False, analyzer: str = "ai_detect") -> dict:
    return {
        "track_id": track_id,
        "analyzer": analyzer,
        "version": "v1",
        "status": "ok",
        "result": {"ai_detected": ai, "score": 0.9 if ai else 0.01},
        "error": None,
        "audio_sha256": "a" * 64,
        "video_id": f"vid_{track_id}",
    }


def _status(pg, track_id: str, analyzer: str = "ai_detect") -> str | None:
    rows = pg.execute(
        "SELECT status FROM track_analyses WHERE track_id = :t AND analyzer = :a",
        {"t": track_id, "a": analyzer},
    )
    return rows[0]["status"] if rows else None


def test_claim_leases_ytmusic_tracks_newest_first_within_limit(repo) -> None:
    rows = repo.claim_analysis(limit=2, analyzers=["ai_detect"], lease_id=L1, now=T0)
    assert [r["track_id"] for r in rows] == ["new", "mid"]
    assert rows[0] == {
        "track_id": "new",
        "video_id": "vid_new",
        "length_ms": 200000,
        "analyzers": ["ai_detect"],
    }


def test_claim_skips_tracks_without_ytmusic_match(repo) -> None:
    rows = repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L1, now=T0)
    assert {r["track_id"] for r in rows} == {"old", "mid", "new"}


def test_live_lease_blocks_a_second_claim_until_it_expires(repo) -> None:
    repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L1, now=T0)
    assert repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L2, now=T0) == []
    later = T0 + timedelta(minutes=31)
    again = repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L2, now=later)
    assert {r["track_id"] for r in again} == {"old", "mid", "new"}


def _leased(pg) -> int:
    return pg.execute("SELECT count(*) AS n FROM track_analyses WHERE status = 'leased'")[0]["n"]


def test_a_retried_claim_gets_the_same_tracks_back(repo, pg) -> None:
    first = repo.claim_analysis(limit=2, analyzers=["ai_detect"], lease_id=L1, now=T0)
    retry = repo.claim_analysis(limit=2, analyzers=["ai_detect"], lease_id=L1, now=T0)
    assert retry == first
    assert _leased(pg) == 2


class _InTransaction:
    """A Data API client whose statements stay uncommitted in one transaction."""

    def __init__(self, client) -> None:
        self.client, self.tx = client, client.begin_transaction()

    def execute(self, sql, params=None):
        return self.client.execute(sql, params, transaction_id=self.tx)


def test_a_retry_racing_the_first_claim_gets_its_tracks(repo, pg) -> None:
    """The gateway gave up on the first claim (a cold Aurora) while it still ran: the retry
    picks the same tracks, waits on their rows and must get them, not an empty claim."""
    first_api = _InTransaction(PgDataAPIClient(os.environ["TEST_DATABASE_URL"]))
    first = ClouderRepository(first_api).claim_analysis(
        limit=2, analyzers=["ai_detect"], lease_id=L1, now=T0
    )
    with ThreadPoolExecutor(1) as pool:
        retry = pool.submit(
            repo.claim_analysis, limit=2, analyzers=["ai_detect"], lease_id=L1, now=T0
        )
        time.sleep(0.5)  # the retry is now blocked on the first claim's rows
        first_api.client.commit_transaction(first_api.tx)
        assert retry.result(timeout=10) == first
    first_api.client.close()
    assert _leased(pg) == 2


def test_claim_returns_only_the_missing_analyzers(repo) -> None:
    repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L1, now=T0)
    repo.record_analysis_results(lease_id=L1, items=[_ok("new")], now=T0)
    rows = repo.claim_analysis(
        limit=10, analyzers=["ai_detect", "embed"], lease_id=L2, now=T0 + timedelta(hours=1)
    )
    by_id = {r["track_id"]: r["analyzers"] for r in rows}
    assert by_id["new"] == ["embed"]
    assert by_id["old"] == ["ai_detect", "embed"]


def test_failed_is_never_claimed_again(repo) -> None:
    repo.claim_analysis(limit=1, analyzers=["ai_detect"], lease_id=L1, now=T0)
    failed = {**_ok("new"), "status": "failed", "result": None, "error": "Video unavailable"}
    assert repo.record_analysis_results(lease_id=L1, items=[failed], now=T0) == []
    rows = repo.claim_analysis(
        limit=10, analyzers=["ai_detect"], lease_id=L2, now=T0 + timedelta(days=1)
    )
    assert "new" not in {r["track_id"] for r in rows}


def test_results_store_the_leased_row(repo, pg) -> None:
    repo.claim_analysis(limit=1, analyzers=["ai_detect"], lease_id=L1, now=T0)
    assert repo.record_analysis_results(lease_id=L1, items=[_ok("new", ai=True)], now=T0) == []
    row = pg.execute("SELECT * FROM track_analyses WHERE track_id = 'new'")[0]
    assert row["status"] == "ok"
    assert row["version"] == "v1"
    assert row["result"] == {"ai_detected": True, "score": 0.9}
    assert row["audio_sha256"] == "a" * 64
    assert row["video_id"] == "vid_new"
    assert row["lease_id"] is None and row["leased_until"] is None
    assert row["analyzed_at"] is not None


def test_result_under_a_lost_lease_is_rejected_and_the_new_lease_kept(repo, pg) -> None:
    repo.claim_analysis(limit=1, analyzers=["ai_detect"], lease_id=L1, now=T0)
    repo.claim_analysis(
        limit=1, analyzers=["ai_detect"], lease_id=L2, now=T0 + timedelta(minutes=31)
    )
    rejected = repo.record_analysis_results(lease_id=L1, items=[_ok("new")], now=T0)
    assert rejected == [{"track_id": "new", "analyzer": "ai_detect", "reason": "lease_lost"}]
    row = pg.execute("SELECT status, CAST(lease_id AS text) AS l FROM track_analyses")[0]
    assert (row["status"], row["l"]) == ("leased", L2)


def test_status_counts_and_heartbeat(repo) -> None:
    repo.claim_analysis(limit=3, analyzers=["ai_detect"], lease_id=L1, now=T0)
    failed = {**_ok("old"), "status": "failed", "result": None, "error": "gone"}
    repo.record_analysis_results(
        lease_id=L1, items=[_ok("new", ai=True), _ok("mid"), failed], now=T0
    )
    status = repo.analysis_status(now=T0)
    assert status["last_claim_at"] == T0
    assert status["last_result_at"] == T0
    assert status["analyzers"] == [
        {
            "name": "ai_detect",
            "due": 0,
            "leased": 0,
            "ok": 2,
            "ai_detected": 1,
            "failed": 1,
            "unusable_source": 0,
            "last_result_at": T0,
        }
    ]
    # an ai_detect flag is no part of the AI level
    assert status["pair"] == {"high": 0, "medium": 0, "low": 0, "clean": 0}


@pytest.mark.parametrize("analyzer", ["ai_lofcz", "ai_deezer"])
def test_status_counts_ai_detected_for_pair_analyzers(repo, analyzer) -> None:
    repo.claim_analysis(limit=2, analyzers=[analyzer], lease_id=L1, now=T0)
    repo.record_analysis_results(
        lease_id=L1,
        items=[_ok("new", ai=True, analyzer=analyzer), _ok("mid", analyzer=analyzer)],
        now=T0,
    )
    (ai,) = repo.analysis_status(now=T0)["analyzers"]
    assert (ai["name"], ai["ok"], ai["ai_detected"]) == (analyzer, 2, 1)


def test_status_counts_tracks_per_ai_level(repo, pg) -> None:
    _track(pg, "none", T0 - timedelta(days=4), ytmusic="vid_none")
    repo.claim_analysis(limit=4, analyzers=["ai_deezer", "ai_lofcz"], lease_id=L1, now=T0)
    items = [
        _ok("new", ai=True, analyzer="ai_lofcz"),
        _ok("new", ai=True, analyzer="ai_deezer"),
        _ok("mid", analyzer="ai_lofcz"),
        _ok("mid", ai=True, analyzer="ai_deezer"),
        _ok("old", ai=True, analyzer="ai_lofcz"),
        _ok("old", analyzer="ai_deezer"),
        _ok("none", analyzer="ai_lofcz"),
        _ok("none", analyzer="ai_deezer"),
    ]
    repo.record_analysis_results(lease_id=L1, items=items, now=T0)
    assert repo.analysis_status(now=T0)["pair"] == {"high": 1, "medium": 1, "low": 1, "clean": 1}


def test_status_counts_due_and_expired_leases(repo) -> None:
    repo.claim_analysis(limit=1, analyzers=["ai_detect"], lease_id=L1, now=T0)
    (ai,) = repo.analysis_status(now=T0)["analyzers"]
    assert (ai["due"], ai["leased"], ai["last_result_at"]) == (2, 1, None)
    (ai,) = repo.analysis_status(now=T0 + timedelta(minutes=31))["analyzers"]
    assert (ai["due"], ai["leased"]) == (3, 0)


def test_status_before_any_claim(repo) -> None:
    status = repo.analysis_status(now=T0)
    assert status == {
        "last_claim_at": None,
        "last_result_at": None,
        "analyzers": [],
        "pair": {"high": 0, "medium": 0, "low": 0, "clean": 0},
        "queue": {"total": 3, "waiting": 3, "in_progress": 0, "failed": 0, "unusable": 0},
        "profile": {
            "total": 3,
            "waiting": 3,
            "in_progress": 0,
            "profiled": 0,
            "failed": 0,
            "unusable": 0,
        },
        "models": {"count": 0, "last_trained_at": None},
    }


def _row(pg, track_id: str, analyzer: str, status: str, *, ai: bool = False, until=None) -> None:
    pg.execute(
        "INSERT INTO track_analyses (track_id, analyzer, status, result, leased_until)"
        " VALUES (:t, :a, :s, CAST(:r AS jsonb), :u)",
        {
            "t": track_id,
            "a": analyzer,
            "s": status,
            "r": f'{{"ai_detected": {str(ai).lower()}}}' if status == "ok" else None,
            "u": until,
        },
    )


def test_status_pair_clean_and_queue(repo, pg) -> None:
    for tid in ("one", "unus", "unfail", "flagunus", "exp", "live", "none", "detect"):
        _track(pg, tid, T0 - timedelta(days=5), ytmusic=f"vid_{tid}")
    rows = [
        ("new", "ai_lofcz", "ok", False),  # clean, analyzed
        ("new", "ai_deezer", "ok", False),
        ("new", "ai_detect", "ok", True),  # ArtifactNet drives nothing
        ("mid", "ai_lofcz", "ok", False),  # low, analyzed
        ("mid", "ai_deezer", "ok", True),
        ("old", "ai_lofcz", "ok", False),  # one ok + one failed
        ("old", "ai_deezer", "failed", False),
        ("one", "ai_lofcz", "ok", False),  # only one analyzer done: waiting
        ("unus", "ai_lofcz", "unusable_source", False),
        ("unus", "ai_deezer", "ok", False),
        ("unfail", "ai_lofcz", "unusable_source", False),  # failed wins
        ("unfail", "ai_deezer", "failed", False),
        ("detect", "ai_detect", "ok", False),  # no pair row: waiting
        ("flagunus", "ai_lofcz", "ok", True),  # a flag wins: medium, like its badge
        ("flagunus", "ai_deezer", "unusable_source", False),
    ]
    for tid, analyzer, st, ai in rows:
        _row(pg, tid, analyzer, st, ai=ai)
    _row(pg, "exp", "ai_lofcz", "leased", until=T0 - timedelta(minutes=1))  # expired: waiting
    _row(pg, "exp", "ai_deezer", "ok")
    _row(pg, "live", "ai_lofcz", "leased", until=T0 + timedelta(minutes=30))
    _row(pg, "live", "ai_deezer", "leased", until=T0 + timedelta(minutes=30))

    status = repo.analysis_status(now=T0)
    assert status["pair"] == {"high": 0, "medium": 1, "low": 1, "clean": 1}
    # one, exp, none, detect wait; live is in progress; no-yt has no matched video.
    # Every matched track lands in exactly one bucket.
    queue = {"total": 11, "waiting": 4, "in_progress": 1, "failed": 2, "unusable": 1}
    assert status["queue"] == queue
    rest = sum(v for k, v in queue.items() if k != "total")
    assert sum(status["pair"].values()) + rest == queue["total"]
    later = repo.analysis_status(now=T0 + timedelta(minutes=31))
    assert (later["queue"]["waiting"], later["queue"]["in_progress"]) == (5, 0)


def _finish_all(repo) -> None:
    repo.claim_analysis(limit=10, analyzers=["ai_detect"], lease_id=L1, now=T0)
    failed = {**_ok("old"), "status": "failed", "result": None, "error": "gone"}
    unusable = {**_ok("mid"), "status": "unusable_source", "result": None, "error": "no 251"}
    repo.record_analysis_results(lease_id=L1, items=[_ok("new"), unusable, failed], now=T0)


def test_requeue_all_keeps_failed_and_live_leases(repo, pg) -> None:
    _finish_all(repo)
    _track(pg, "fresh", T0, ytmusic="vid_fresh")
    repo.claim_analysis(limit=1, analyzers=["ai_detect"], lease_id=L2, now=T0)
    n = repo.requeue_analysis(
        analyzer="ai_detect", scope="all", days=None, include_failed=False, now=T0
    )
    assert n == 2
    assert _status(pg, "new") is None and _status(pg, "mid") is None
    assert _status(pg, "old") == "failed"
    assert _status(pg, "fresh") == "leased"


def test_requeue_with_failed(repo, pg) -> None:
    _finish_all(repo)
    n = repo.requeue_analysis(
        analyzer="ai_detect", scope="all", days=None, include_failed=True, now=T0
    )
    assert n == 3
    assert _status(pg, "old") is None


def test_requeue_recent_scope(repo, pg) -> None:
    _finish_all(repo)
    n = repo.requeue_analysis(
        analyzer="ai_detect", scope="recent", days=1, include_failed=True, now=T0
    )
    assert n == 1  # only "new" was created within the last day
    assert _status(pg, "new") is None and _status(pg, "mid") == "unusable_source"


def test_requeue_categories_scope(repo, pg) -> None:
    _finish_all(repo)
    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "INSERT INTO categories (id, user_id, style_id, name, normalized_name, created_at,"
        " updated_at) VALUES ('cat', 'u1', 'st', 'C', 'c', now(), now())"
    )
    pg.execute(
        "INSERT INTO category_tracks (category_id, track_id, added_at) VALUES ('cat', 'mid', now())"
    )
    n = repo.requeue_analysis(
        analyzer="ai_detect", scope="categories", days=None, include_failed=False, now=T0
    )
    assert n == 1
    assert _status(pg, "mid") is None and _status(pg, "new") == "ok"


def test_claim_goes_open_triage_then_newest_release(repo, pg) -> None:
    # The owner's target number one (2026-10-23): a track waiting in an open triage block
    # comes first; then release date alone decides, so labeled or discarded tracks wait
    # their turn behind fresher releases.
    _track(pg, "fresh", T0, ytmusic="v1")
    _track(pg, "in-cat", T0 - timedelta(days=40), ytmusic="v2")
    _track(pg, "discarded", T0 - timedelta(days=50), ytmusic="v3")
    _track(pg, "in-triage", T0 - timedelta(days=60), ytmusic="v4")
    for tid, published in [
        ("fresh", "2026-10-10"),
        ("in-cat", "2026-03-01"),
        ("discarded", "2026-02-01"),
        ("in-triage", "2026-01-01"),
    ]:
        pg.execute(
            "UPDATE clouder_tracks SET publish_date = CAST(:p AS date) WHERE id = :id",
            {"id": tid, "p": published},
        )
    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "INSERT INTO categories (id, user_id, style_id, name, normalized_name, created_at, updated_at)"
        " VALUES ('cat', 'u1', 'st', 'C', 'c', now(), now())"
    )
    # in-triage is labeled too: it still appears once.
    pg.execute(
        "INSERT INTO category_tracks (category_id, track_id, added_at)"
        " VALUES ('cat', 'in-cat', now()), ('cat', 'in-triage', now())"
    )
    pg.execute(
        "INSERT INTO triage_blocks (id, user_id, style_id, name, date_from, date_to, status,"
        " created_at, updated_at) VALUES ('open', 'u1', 'st', 'B', '2026-01-01', '2026-01-07',"
        " 'IN_PROGRESS', now(), now()), ('done', 'u1', 'st', 'B2', '2026-02-01', '2026-02-07',"
        " 'FINALIZED', now(), now())"
    )
    pg.execute(
        "INSERT INTO triage_buckets (id, triage_block_id, bucket_type, created_at)"
        " VALUES ('b-new', 'open', 'NEW', now()), ('b-disc', 'done', 'DISCARD', now())"
    )
    pg.execute(
        "INSERT INTO triage_bucket_tracks (triage_bucket_id, track_id, added_at)"
        " VALUES ('b-new', 'in-triage', now()), ('b-disc', 'discarded', now())"
    )
    rows = repo.claim_analysis(limit=10, analyzers=["ai_lofcz"], lease_id=L1, now=T0)
    ids = [r["track_id"] for r in rows]
    assert ids[:4] == ["in-triage", "fresh", "in-cat", "discarded"]
    assert len(ids) == len(set(ids))


def _seed_triage(pg) -> None:
    """u1 with category cat; an open block ob (NEW, DISCARD, STAGING of cat) and a finalized
    block fb (NEW, DISCARD)."""
    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "INSERT INTO categories (id, user_id, style_id, name, normalized_name, created_at,"
        " updated_at) VALUES ('cat', 'u1', 'st', 'C', 'c', now(), now())"
    )
    for block, status in (("ob", "IN_PROGRESS"), ("fb", "FINALIZED")):
        pg.execute(
            "INSERT INTO triage_blocks (id, user_id, style_id, name, date_from, date_to, status,"
            " created_at, updated_at) VALUES (:b, 'u1', 'st', :b, '2026-10-01', '2026-10-07', :s,"
            " now(), now())",
            {"b": block, "s": status},
        )
    for bucket, block, kind, category in (
        ("ob-new", "ob", "NEW", None),
        ("ob-dis", "ob", "DISCARD", None),
        ("ob-stg", "ob", "STAGING", "cat"),
        ("fb-new", "fb", "NEW", None),
        ("fb-dis", "fb", "DISCARD", None),
    ):
        pg.execute(
            "INSERT INTO triage_buckets (id, triage_block_id, bucket_type, category_id, inactive,"
            " created_at) VALUES (:id, :b, :k, :c, FALSE, now())",
            {"id": bucket, "b": block, "k": kind, "c": category},
        )


def _buckets(pg, track_id: str) -> list[str]:
    rows = pg.execute(
        "SELECT triage_bucket_id AS b FROM triage_bucket_tracks WHERE track_id = :t ORDER BY 1",
        {"t": track_id},
    )
    return [r["b"] for r in rows]


def test_ai_flag_takes_the_track_out_of_play(repo, pg) -> None:
    _seed_triage(pg)
    # mid waits in the open block's staging (and sits in the finalized block's NEW), old in the
    # open NEW; new was kept in cat from the finalized block and carries a tag.
    pg.execute(
        "INSERT INTO triage_bucket_tracks (triage_bucket_id, track_id, added_at) VALUES"
        " ('ob-stg', 'mid', now()), ('fb-new', 'mid', now()), ('ob-new', 'old', now())"
    )
    pg.execute(
        "INSERT INTO category_tracks (category_id, track_id, added_at, source_triage_block_id)"
        " VALUES ('cat', 'new', now(), 'fb')"
    )
    pg.execute(
        "INSERT INTO user_tags (id, user_id, name, normalized_name, color, created_at, updated_at)"
        " VALUES ('tag', 'u1', 'T', 't', 'red', now(), now())"
    )
    pg.execute(
        "INSERT INTO track_tags (user_id, track_id, tag_id, created_at)"
        " VALUES ('u1', 'new', 'tag', now())"
    )
    repo.claim_analysis(limit=3, analyzers=["ai_lofcz"], lease_id=L1, now=T0)
    items = [
        _ok("new", ai=True, analyzer="ai_lofcz"),
        _ok("mid", ai=True, analyzer="ai_lofcz"),
        _ok("old", analyzer="ai_lofcz"),
    ]
    repo.record_analysis_results(lease_id=L1, items=items, now=T0)
    assert _buckets(pg, "mid") == ["fb-new", "ob-dis"]  # out of the open staging; fb untouched
    assert _buckets(pg, "old") == ["ob-new"]
    assert _buckets(pg, "new") == ["fb-dis"]  # left cat for the DISCARD of its source block
    assert not pg.execute("SELECT 1 FROM category_tracks WHERE track_id = 'new'")
    assert not pg.execute("SELECT 1 FROM track_tags WHERE track_id = 'new'")


def test_new_block_puts_ai_flagged_tracks_in_discard(repo, pg) -> None:
    from datetime import date

    from collector.curation.triage_repository import TriageRepository

    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "UPDATE clouder_tracks SET publish_date = '2026-10-03', spotify_release_date = '2026-10-03'"
    )
    repo.claim_analysis(limit=3, analyzers=["ai_deezer"], lease_id=L1, now=T0)
    repo.record_analysis_results(
        lease_id=L1,
        items=[
            _ok("new", ai=True, analyzer="ai_deezer"),
            _ok("mid", analyzer="ai_deezer"),
            {**_ok("old", analyzer="ai_deezer"), "result": {"ai_detected": True, "score": 0.59}},
        ],
        now=T0,
    )
    block = TriageRepository(pg).create_block(
        user_id="u1",
        style_id="st",
        name="W",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 7),
    )
    discard = next(b.id for b in block.buckets if b.bucket_type == "DISCARD")
    rows = pg.execute(
        "SELECT track_id FROM triage_bucket_tracks WHERE triage_bucket_id = :b", {"b": discard}
    )
    assert [r["track_id"] for r in rows] == ["new"]  # a Deezer-only flag counts from 0.6 up


def test_a_weak_deezer_only_flag_keeps_the_track_in_play(repo, pg) -> None:
    _seed_triage(pg)
    pg.execute(
        "INSERT INTO triage_bucket_tracks (triage_bucket_id, track_id, added_at) VALUES"
        " ('ob-new', 'mid', now()), ('ob-new', 'old', now())"
    )
    repo.claim_analysis(limit=3, analyzers=["ai_deezer"], lease_id=L1, now=T0)
    weak = _ok("mid", ai=True, analyzer="ai_deezer")
    strong = _ok("old", ai=True, analyzer="ai_deezer")
    weak["result"]["score"], strong["result"]["score"] = 0.59, 0.6
    repo.record_analysis_results(lease_id=L1, items=[weak, strong], now=T0)
    assert _buckets(pg, "mid") == ["ob-new"]  # under 0.6: the yellow badge only
    assert _buckets(pg, "old") == ["ob-dis"]


def test_a_block_that_opted_out_keeps_its_ai_tracks(repo, pg) -> None:
    _seed_triage(pg)
    pg.execute("UPDATE triage_blocks SET ai_to_discard = FALSE")  # both blocks unticked the rule
    pg.execute(
        "INSERT INTO triage_bucket_tracks (triage_bucket_id, track_id, added_at)"
        " VALUES ('ob-stg', 'mid', now())"
    )
    pg.execute(
        "INSERT INTO category_tracks (category_id, track_id, added_at, source_triage_block_id)"
        " VALUES ('cat', 'new', now(), 'fb'), ('cat', 'old', now(), NULL)"
    )
    repo.claim_analysis(limit=3, analyzers=["ai_lofcz"], lease_id=L1, now=T0)
    items = [_ok(t, ai=True, analyzer="ai_lofcz") for t in ("new", "mid", "old")]
    repo.record_analysis_results(lease_id=L1, items=items, now=T0)
    assert _buckets(pg, "mid") == ["ob-stg"] and _buckets(pg, "new") == []
    kept = pg.execute("SELECT track_id FROM category_tracks ORDER BY 1")
    assert [r["track_id"] for r in kept] == ["new"]  # opted-out source block; a hand-added one goes


def test_a_new_block_can_untick_the_ai_rule(repo, pg) -> None:
    from datetime import date

    from collector.curation.triage_repository import TriageRepository

    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "UPDATE clouder_tracks SET publish_date = '2026-10-03', spotify_release_date = '2026-10-03'"
    )
    repo.claim_analysis(limit=3, analyzers=["ai_lofcz"], lease_id=L1, now=T0)
    repo.record_analysis_results(
        lease_id=L1, items=[_ok("new", ai=True, analyzer="ai_lofcz")], now=T0
    )
    block = TriageRepository(pg).create_block(
        user_id="u1",
        style_id="st",
        name="W",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 7),
        ai_to_discard=False,
    )
    assert block.ai_to_discard is False
    by_type = {b.bucket_type: b.track_count for b in block.buckets}
    assert by_type["DISCARD"] == 0 and by_type["NEW"] == 4  # the flagged track is triaged as usual


def test_claim_takes_open_triage_tracks_first(repo, pg) -> None:
    _seed_triage(pg)
    # old waits in the open block's NEW; mid sits only in the open DISCARD (decided) and the
    # finalized block; new is in no block. The release order alone would give new, mid, old.
    pg.execute(
        "INSERT INTO triage_bucket_tracks (triage_bucket_id, track_id, added_at) VALUES"
        " ('ob-new', 'old', now()), ('ob-dis', 'mid', now()), ('fb-new', 'mid', now())"
    )
    got = repo.claim_analysis(limit=2, analyzers=["ai_lofcz"], lease_id=L1, now=T0)
    assert [g["track_id"] for g in got] == ["old", "new"]
    rest = repo.claim_analysis(limit=2, analyzers=["ai_lofcz"], lease_id=L2, now=T0)
    assert [g["track_id"] for g in rest] == ["mid"]  # no-yt has no video


def test_status_profile_counts(repo) -> None:
    repo.claim_analysis(limit=3, analyzers=["light_profile"], lease_id=L1, now=T0)
    failed = {
        **_ok("mid", analyzer="light_profile"),
        "status": "failed",
        "result": None,
        "error": "gone",
    }
    repo.record_analysis_results(
        lease_id=L1, items=[_ok("new", analyzer="light_profile"), failed], now=T0
    )
    # "old" keeps a live lease: in progress, not waiting
    assert repo.analysis_status(now=T0)["profile"] == {
        "total": 3,
        "waiting": 0,
        "in_progress": 1,
        "profiled": 1,
        "failed": 1,
        "unusable": 0,
    }
    # once the lease runs out, "old" is waiting again
    later = repo.analysis_status(now=T0 + timedelta(days=1))["profile"]
    assert (later["waiting"], later["in_progress"]) == (1, 0)


def test_status_models_block(repo, pg) -> None:
    assert repo.analysis_status(now=T0)["models"] == {"count": 0, "last_trained_at": None}
    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES ('u1', 'sp', 'N', 'u1@example.com', now(), now())"
    )
    pg.execute(
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st2', 'S2', 's2', now(), now())"
    )
    pg.execute(
        "INSERT INTO ml_models (user_id, style_id, version, trained_at)"
        " VALUES ('u1', 'st', 2, :t), ('u1', 'st2', 0, :u)",
        {"t": T0, "u": T0 + timedelta(days=1)},
    )
    assert repo.analysis_status(now=T0)["models"] == {"count": 1, "last_trained_at": T0}


def test_analysis_week_stats_count_the_yt_music_matches(repo, pg) -> None:
    pg.execute(
        "INSERT INTO identity_map (source, entity_type, external_id, clouder_entity_type,"
        " clouder_id, match_type, confidence, first_seen_at, last_seen_at) VALUES"
        " ('beatport', 'style', '90', 'style', 'st', 'auto_create', 1.0, now(), now())"
    )
    for tid, day in (("new", "2026-10-12"), ("mid", "2026-10-12"), ("old", "2026-10-05")):
        pg.execute(
            "UPDATE clouder_tracks SET publish_date = CAST(:p AS date) WHERE id = :id",
            {"p": day, "id": tid},
        )
    # no matched video: outside the base even in the week
    pg.execute("UPDATE clouder_tracks SET publish_date = '2026-10-12' WHERE id = 'no-yt'")
    _row(pg, "new", "ai_lofcz", "ok", ai=True)  # checked, AI
    _row(pg, "new", "ai_deezer", "ok")
    _row(pg, "new", "light_profile", "ok")
    _row(pg, "mid", "ai_lofcz", "ok")  # the other detector still leased: not checked
    _row(pg, "mid", "ai_deezer", "leased", until=T0 + timedelta(minutes=30))
    _row(pg, "mid", "light_profile", "failed")  # a final profile state is done
    _row(pg, "old", "ai_lofcz", "failed")  # checked, no verdict
    rows = sorted(repo.analysis_stats_for_year(2026), key=lambda r: r["week_number"])
    assert [
        (
            r["beatport_style_id"],
            int(r["week_number"]),
            r["total"],
            r["checked"],
            r["ai"],
            r["profiled"],
        )
        for r in rows
    ] == [("90", 40, 1, 1, 0, 0), ("90", 41, 2, 1, 1, 2)]
