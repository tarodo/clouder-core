"""Public page storage on real PostgreSQL."""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from collector.curation import (
    EpisodeNumberTakenError,
    InvalidStateError,
    PlaylistNotFoundError,
    PublicPageOwnedError,
)
from collector.curation.playlists_repository import PlaylistsRepository
from collector.pg_client import PgClient
from collector.public_page.model import EpisodeIn, PageSettingsIn
from collector.public_page.repository import PublicPageRepository
from collector.user_deletion import delete_user

_NOW = datetime(2026, 12, 30, tzinfo=UTC)
VID = "Q4L8aXnnhno"


@pytest.fixture(params=["data-api", "pg-client"])
def env(pg, request):
    # PgClient (production) returns dates, timestamps and JSON as strings.
    client = pg if request.param == "data-api" else PgClient(os.environ["TEST_DATABASE_URL"])
    pg.execute(
        "INSERT INTO clouder_styles (id, name, normalized_name, created_at, updated_at)"
        " VALUES ('st', 'DnB', 'dnb', now(), now()) ON CONFLICT DO NOTHING"
    )

    users: list[str] = []

    def user() -> str:
        uid = str(uuid.uuid4())
        users.append(uid)
        pg.execute(
            "INSERT INTO users (id, spotify_id, display_name, email, created_at, updated_at)"
            " VALUES (:u, 'sp' || :u, 'N', :u || '@example.com', now(), now())",
            {"u": uid},
        )
        return uid

    uid = user()

    def playlist(*, master: bool = False, tracks: tuple[str, ...] = (), owner: str = uid) -> str:
        pid = str(uuid.uuid4())
        pg.execute(
            "INSERT INTO playlists (id, user_id, name, normalized_name, is_master,"
            " spotify_playlist_id, ytmusic_playlist_id, created_at, updated_at)"
            " VALUES (:id, :u, :id, :id, :m, 'sp-pl', 'yt-pl', now(), now())",
            {"id": pid, "u": owner, "m": master},
        )
        for i, t in enumerate(tracks):
            pg.execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position, added_at)"
                " VALUES (:p, :t, :i, now())",
                {"p": pid, "t": t, "i": i},
            )
        return pid

    def track(title: str, *, mix=None, artists=(), spotify=None, video=None, ms=200_000) -> str:
        tid = str(uuid.uuid4())
        pg.execute(
            "INSERT INTO clouder_tracks (id, title, normalized_title, mix_name, style_id,"
            " spotify_id, length_ms, created_at, updated_at)"
            " VALUES (:t, :title, :title, :mix, 'st', :sp, :ms, now(), now())",
            {"t": tid, "title": title, "mix": mix, "sp": spotify, "ms": ms},
        )
        for name, role in artists:
            aid = str(uuid.uuid4())
            pg.execute(
                "INSERT INTO clouder_artists (id, name, normalized_name, created_at, updated_at)"
                " VALUES (:a, :n, :a, now(), now())",
                {"a": aid, "n": name},
            )
            pg.execute(
                "INSERT INTO clouder_track_artists (track_id, artist_id, role) VALUES (:t, :a, :r)",
                {"t": tid, "a": aid, "r": role},
            )
        if video:
            pg.execute(
                "INSERT INTO vendor_track_map (clouder_track_id, vendor, vendor_track_id,"
                " match_type, confidence, matched_at, payload)"
                " VALUES (:t, 'ytmusic', :v, 'isrc', 1, now(), '{}'::jsonb)",
                {"t": tid, "v": video},
            )
        return tid

    yield SimpleNamespace(
        pg=pg, uid=uid, user=user, playlist=playlist, track=track, repo=PublicPageRepository(client)
    )
    for u in users:  # truncate_canonical refuses a database with users
        delete_user(pg, u)


def _settings(*playlist_ids: str) -> dict:
    colors = ("#ff4527", "#7fd0ff", "#8fb8a2")
    themes: list[dict | None] = [
        {
            "playlist_id": pid,
            "name": f"Theme {i}",
            "color": colors[i],
            "description": {"ru": "р", "en": "e"},
        }
        for i, pid in enumerate(playlist_ids)
    ]
    return PageSettingsIn.model_validate(
        {
            "tagline": {"ru": "Лучший DnB недели", "en": "The best DnB of the week"},
            "socials": {},
            "themes": themes + [None] * (3 - len(themes)),
        }
    ).model_dump()


def _episode(number: int, **over) -> EpisodeIn:
    return EpisodeIn.model_validate(
        {
            "number": number,
            "date": "2026-12-26",
            "title_ru": f"Выпуск {number}",
            "title_en": f"Episode {number}",
            "picked_from": 500,
            "youtube_url": f"https://youtu.be/{VID}",
        }
        | over
    )


def test_settings_round_trip_and_update(env) -> None:
    assert env.repo.get_page(env.uid) is None
    first = _settings(env.playlist(master=True))
    env.repo.save_settings(env.uid, first, _NOW)
    page = env.repo.get_page(env.uid)
    assert page.settings == first and page.last_published_at is None
    second = _settings()
    env.repo.save_settings(env.uid, second, _NOW)
    assert env.repo.get_page(env.uid).settings == second


def test_a_second_admin_cannot_take_the_site(env) -> None:
    env.repo.save_settings(env.uid, _settings(), _NOW)
    other = env.user()
    with pytest.raises(PublicPageOwnedError):
        env.repo.save_settings(other, _settings(), _NOW)
    with pytest.raises(PublicPageOwnedError):
        env.repo.ensure_owner(other)
    env.repo.ensure_owner(env.uid)


def test_a_theme_must_be_the_users_own_master(env) -> None:
    with pytest.raises(InvalidStateError):
        env.repo.save_settings(env.uid, _settings(env.playlist()), _NOW)
    foreign = env.playlist(master=True, owner=env.user())
    with pytest.raises(PlaylistNotFoundError):
        env.repo.save_settings(env.uid, _settings(foreign), _NOW)


def test_episode_is_saved_edited_and_removed(env) -> None:
    pid = env.playlist()
    env.repo.save_episode(env.uid, pid, _episode(3), _NOW)
    env.repo.save_episode(env.uid, pid, _episode(4, picked_from=None), _NOW)
    (row,) = env.repo.list_episodes(env.uid)
    assert (row.playlist_id, row.number, row.picked_from) == (pid, 4, None)
    assert row.date == date(2026, 12, 26) and row.youtube_video_id == VID
    assert env.repo.delete_episode(env.uid, pid) is True
    assert env.repo.delete_episode(env.uid, pid) is False


def test_number_is_unique(env) -> None:
    env.repo.save_episode(env.uid, env.playlist(), _episode(3), _NOW)
    with pytest.raises(EpisodeNumberTakenError):
        env.repo.save_episode(env.uid, env.playlist(), _episode(3), _NOW)


def test_master_and_foreign_playlists_are_not_episodes(env) -> None:
    with pytest.raises(InvalidStateError):
        env.repo.save_episode(env.uid, env.playlist(master=True), _episode(3), _NOW)
    with pytest.raises(PlaylistNotFoundError):
        env.repo.save_episode(env.uid, env.playlist(owner=env.user()), _episode(3), _NOW)


def test_an_episode_cannot_become_a_master(env) -> None:
    pid = env.playlist()
    env.repo.save_episode(env.uid, pid, _episode(3), _NOW)
    with pytest.raises(InvalidStateError):
        PlaylistsRepository(env.pg).patch(
            user_id=env.uid,
            playlist_id=pid,
            name=None,
            normalized_name=None,
            description=None,
            is_public=None,
            status=None,
            is_master=True,
            now=_NOW,
        )


def test_deleting_the_playlist_frees_the_number(env) -> None:
    pid = env.playlist()
    env.repo.save_episode(env.uid, pid, _episode(3), _NOW)
    assert PlaylistsRepository(env.pg).soft_delete(user_id=env.uid, playlist_id=pid, now=_NOW)
    assert env.repo.list_episodes(env.uid) == []
    env.repo.save_episode(env.uid, env.playlist(), _episode(3), _NOW)


def test_deleting_someone_elses_playlist_keeps_its_episode(env) -> None:
    pid = env.playlist()
    env.repo.save_episode(env.uid, pid, _episode(3), _NOW)
    assert not PlaylistsRepository(env.pg).soft_delete(
        user_id=env.user(), playlist_id=pid, now=_NOW
    )
    assert len(env.repo.list_episodes(env.uid)) == 1


def test_load_gathers_the_whole_page(env) -> None:
    a = env.track(
        "Blackout",
        mix="Futurebound Remix",
        artists=(("Todd Terry", "main"), ("Futurebound", "main")),
        spotify="sp-a",
        video="aaaaaaaaaaa",
    )
    b = env.track("Vostok", mix="Original Mix", ms=None)
    red, gone = env.playlist(master=True), env.playlist(master=True)
    env.repo.save_settings(env.uid, _settings(red, gone) | {"avatar": "/9j/"}, _NOW)
    env.pg.execute("UPDATE playlists SET deleted_at = now() WHERE id = :id", {"id": gone})
    env.repo.save_episode(env.uid, env.playlist(tracks=(a,)), _episode(2), _NOW)
    env.repo.save_episode(env.uid, env.playlist(tracks=(b, a)), _episode(3), _NOW)
    env.repo.save_episode(env.uid, env.playlist(), _episode(1, youtube_url=None), _NOW)

    data = env.repo.load(env.uid)

    assert [t.playlist_id for t in data.themes] == [red]
    assert data.themes[0].spotify_playlist_id == "sp-pl"
    assert data.tagline.ru == "Лучший DnB недели" and data.avatar == "/9j/"
    assert [e.number for e in data.episodes] == [3, 2, 1]
    newest = data.episodes[0]
    assert [t.title for t in newest.tracks] == ["Vostok", "Blackout (Futurebound Remix)"]
    assert newest.tracks[1].artists == "Futurebound, Todd Terry"
    assert (newest.tracks[1].spotify_id, newest.tracks[1].video_id) == ("sp-a", "aaaaaaaaaaa")
    assert (newest.tracks[0].video_id, newest.tracks[0].length_ms) == (None, None)
    assert data.episodes[2].tracks == () and data.episodes[2].youtube_video_id is None


def test_changes_waiting_in_either_service_are_seen(env) -> None:
    pid = env.playlist()
    env.repo.save_episode(env.uid, pid, _episode(3), _NOW)
    assert env.repo.load(env.uid).episodes[0].needs_republish is False
    env.pg.execute(
        "UPDATE playlists SET ytmusic_needs_republish = TRUE WHERE id = :id", {"id": pid}
    )
    assert env.repo.load(env.uid).episodes[0].needs_republish is True
    env.pg.execute("UPDATE playlists SET ytmusic_playlist_id = NULL WHERE id = :id", {"id": pid})
    assert env.repo.load(env.uid).episodes[0].needs_republish is False


def test_load_without_settings_has_no_themes(env) -> None:
    data = env.repo.load(env.uid)
    assert data.themes == () and data.episodes == () and data.socials == {}


def test_mark_published_records_time_and_digest(env) -> None:
    env.repo.mark_published(env.uid, "digest", _NOW)  # works before settings were ever saved
    page = env.repo.get_page(env.uid)
    assert page.published_digest == "digest" and page.last_published_at == _NOW
    json.dumps(page.settings)


def test_user_deletion_covers_the_page(env) -> None:
    env.repo.save_settings(env.uid, _settings(), _NOW)
    env.repo.save_episode(env.uid, env.playlist(), _episode(3), _NOW)
    counts = delete_user(env.pg, env.uid)
    assert counts["public_pages"] == 1 and counts["playlist_episodes"] == 1
