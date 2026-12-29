"""Merge-into-master and single-track move on real PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from collector.curation import InvalidStateError, PlaylistNotFoundError, PlaylistTrackLimitError
from collector.curation import playlists_ordering as ord_mod
from collector.curation.playlists_repository import PlaylistsRepository
from collector.user_deletion import delete_user

_NOW = datetime(2026, 12, 20, tzinfo=UTC)


@pytest.fixture
def env(pg):
    uid = str(uuid.uuid4())
    pg.execute(
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st', 'Techno', 'techno', now(), now()) ON CONFLICT DO NOTHING"
    )
    pg.execute(
        "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
        " VALUES (:u, 'sp' || :u, 'N', :u || '@example.com', now(), now())",
        {"u": uid},
    )
    made: set[str] = set()

    def playlist(pid: str, tracks: list[str], *, master=False, published=False, user=uid) -> str:
        for t in tracks:
            if t not in made:
                made.add(t)
                pg.execute(
                    "INSERT INTO clouder_tracks (id, title, normalized_title, style_id,"
                    " created_at, updated_at) VALUES (:t, 'T', 't', 'st', now(), now())"
                    " ON CONFLICT DO NOTHING",
                    {"t": t},
                )
        pg.execute(
            "INSERT INTO playlists (id, user_id, name, normalized_name, is_master,"
            " spotify_playlist_id, created_at, updated_at)"
            " VALUES (:id, :u, :id, :id, :m, :sp, now(), now())",
            {"id": pid, "u": user, "m": master, "sp": "sp1" if published else None},
        )
        for i, t in enumerate(tracks):
            pg.execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position, added_at)"
                " VALUES (:p, :t, :i, now())",
                {"p": pid, "t": t, "i": i},
            )
        return pid

    class E:
        pass

    e = E()
    e.uid, e.pg, e.playlist = uid, pg, playlist
    e.repo = PlaylistsRepository(data_api=pg)
    yield e
    delete_user(pg, uid)


def _order(pg, pid: str) -> list[str]:
    rows = pg.execute(
        "SELECT track_id, position FROM playlist_tracks WHERE playlist_id = :p ORDER BY position",
        {"p": pid},
    )
    assert [r["position"] for r in rows] == list(range(len(rows)))
    return [r["track_id"] for r in rows]


def _col(pg, pid: str, col: str):
    return pg.execute(f"SELECT {col} AS v FROM playlists WHERE id = :p", {"p": pid})[0]["v"]


def _merge(e, src="src", dst="mst", uid=None, **kw):
    return e.repo.merge_into_master(
        user_id=uid or e.uid, source_id=src, master_id=dst, now=_NOW, **kw
    )


def _append(e, tracks, **kw):
    return e.repo.append_tracks(user_id=e.uid, playlist_id="mst", track_ids=tracks, now=_NOW, **kw)


def test_merge_prepends_in_source_order(env) -> None:
    env.playlist("mst", ["m1", "m2"], master=True)
    env.playlist("src", ["s1", "s2", "s3"])
    r = _merge(env)
    assert r.added_track_ids == ["s1", "s2", "s3"]
    assert _order(env.pg, "mst") == ["s1", "s2", "s3", "m1", "m2"]
    assert _col(env.pg, "src", "status") == "completed"


def test_merge_skips_existing_and_keeps_their_position(env) -> None:
    env.playlist("mst", ["m1", "s2", "m2"], master=True)
    env.playlist("src", ["s1", "s2", "s3"])
    r = _merge(env)
    assert r.skipped_track_ids == ["s2"]
    assert _order(env.pg, "mst") == ["s1", "s3", "m1", "s2", "m2"]


def test_merge_bottom_appends_in_source_order(env) -> None:
    env.playlist("mst", ["m1", "s2", "m2"], master=True, published=True)
    env.playlist("src", ["s1", "s2", "s3"])
    r = _merge(env, placement="bottom")
    assert r.added_track_ids == ["s1", "s3"]
    assert r.skipped_track_ids == ["s2"]
    assert _order(env.pg, "mst") == ["m1", "s2", "m2", "s1", "s3"]
    assert _col(env.pg, "src", "status") == "completed"
    assert _col(env.pg, "mst", "needs_republish") is True


@pytest.mark.parametrize("placement", ["top", "bottom"])
def test_merge_into_empty_master(env, placement) -> None:
    env.playlist("mst", [], master=True)
    env.playlist("src", ["s1", "s2"])
    _merge(env, placement=placement)
    assert _order(env.pg, "mst") == ["s1", "s2"]


def test_append_defaults_to_bottom(env) -> None:
    env.playlist("mst", ["m1", "m2"], master=True)
    env.playlist("src", ["s1", "s2"])
    assert _append(env, ["s1", "s2"]).position_after == 4
    assert _order(env.pg, "mst") == ["m1", "m2", "s1", "s2"]


def test_append_top_keeps_order_and_skips_duplicates(env) -> None:
    env.playlist("mst", ["m1", "s2", "m2"], master=True, published=True)
    env.playlist("src", ["s1", "s2", "s3"])
    r = _append(env, ["s1", "s2", "s3"], placement="top")
    assert r.added_track_ids == ["s1", "s3"]
    assert r.skipped_duplicates == ["s2"]
    assert r.position_after == 2
    assert _order(env.pg, "mst") == ["s1", "s3", "m1", "s2", "m2"]
    assert _col(env.pg, "mst", "needs_republish") is True


def test_append_top_all_duplicates_changes_nothing(env) -> None:
    env.playlist("mst", ["m1", "m2"], master=True, published=True)
    assert _append(env, ["m2"], placement="top").added_track_ids == []
    assert _order(env.pg, "mst") == ["m1", "m2"]
    assert _col(env.pg, "mst", "needs_republish") is False


def test_merge_empty_source_completes_source(env) -> None:
    env.playlist("mst", ["m1"], master=True, published=True)
    env.playlist("src", [])
    assert _merge(env).added_track_ids == []
    assert _col(env.pg, "src", "status") == "completed"
    assert _order(env.pg, "mst") == ["m1"]
    assert _col(env.pg, "mst", "needs_republish") is False


def test_merge_marks_published_master_dirty(env) -> None:
    env.playlist("mst", ["m1"], master=True, published=True)
    env.playlist("src", ["s1"])
    _merge(env)
    assert _col(env.pg, "mst", "needs_republish") is True


def test_merge_rejects_non_master_target(env) -> None:
    env.playlist("mst", ["m1"])
    env.playlist("src", ["s1"])
    with pytest.raises(InvalidStateError):
        _merge(env)


def test_merge_rejects_master_source(env) -> None:
    env.playlist("mst", ["m1"], master=True)
    env.playlist("src", ["s1"], master=True)
    with pytest.raises(InvalidStateError):
        _merge(env)


def test_merge_rejects_same_playlist(env) -> None:
    env.playlist("mst", ["m1"], master=True)
    with pytest.raises(InvalidStateError):
        _merge(env, src="mst")


def test_merge_other_users_playlist_not_found(env) -> None:
    env.playlist("mst", ["m1"], master=True)
    env.playlist("src", ["s1"])
    with pytest.raises(PlaylistNotFoundError):
        _merge(env, uid=str(uuid.uuid4()))


def test_merge_over_cap_raises_and_writes_nothing(env, monkeypatch) -> None:
    monkeypatch.setattr(ord_mod, "MAX_TRACKS_PER_MASTER", 3)
    env.playlist("mst", ["m1", "m2"], master=True)
    env.playlist("src", ["s1", "s2"])
    with pytest.raises(PlaylistTrackLimitError):
        _merge(env)
    assert _order(env.pg, "mst") == ["m1", "m2"]
    assert _col(env.pg, "src", "status") == "active"


@pytest.mark.parametrize(
    ("track", "pos", "expected"),
    [
        ("a", 2, ["b", "c", "a", "d"]),
        ("d", 1, ["a", "d", "b", "c"]),
        ("c", 0, ["c", "a", "b", "d"]),
        ("a", 99, ["b", "c", "d", "a"]),
    ],
)
def test_move_track(env, track, pos, expected) -> None:
    env.playlist("pl", ["a", "b", "c", "d"], published=True)
    env.repo.move_track(user_id=env.uid, playlist_id="pl", track_id=track, position=pos, now=_NOW)
    assert _order(env.pg, "pl") == expected
    assert _col(env.pg, "pl", "needs_republish") is True


def test_move_unknown_track_not_found(env) -> None:
    env.playlist("pl", ["a"])
    with pytest.raises(PlaylistNotFoundError):
        env.repo.move_track(user_id=env.uid, playlist_id="pl", track_id="zz", position=0, now=_NOW)
