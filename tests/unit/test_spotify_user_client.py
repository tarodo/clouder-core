"""HTTP-shaped unit tests for the user-OAuth Spotify Web API client.

`requests` is stubbed via a simple fake session that records calls and
returns canned responses. No network."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from collector.curation import (
    SpotifyApiError,
    SpotifyNotAuthorizedError,
    SpotifyRateLimitedError,
    SpotifyScopeInsufficientError,
)
from collector.curation.spotify_user_client import (
    SpotifyPlaylistRef,
    SpotifyTrackPayload,
    SpotifyUserClient,
)


class _Resp:
    def __init__(
        self, status_code: int, body: dict | None = None, headers: dict | None = None
    ) -> None:
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}

    def json(self) -> dict:
        return self._body


def _client(session: MagicMock, sleep=lambda _s: None) -> SpotifyUserClient:
    return SpotifyUserClient(
        access_token="tok",
        session=session,
        sleep=sleep,
    )


def test_get_track_returns_payload() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(
        200,
        {
            "id": "spt-abc",
            "name": "Track A",
            "duration_ms": 180000,
            "external_ids": {"isrc": "ISRC1"},
            "artists": [{"id": "art-1", "name": "Art One"}],
        },
    )
    client = _client(session)
    track = client.get_track("spt-abc")
    assert isinstance(track, SpotifyTrackPayload)
    assert track.id == "spt-abc"
    assert track.isrc == "ISRC1"
    assert track.artists[0].name == "Art One"


def test_create_playlist_posts_and_returns_ref() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(
        201,
        {
            "id": "pl-1",
            "external_urls": {"spotify": "https://open.spotify.com/playlist/pl-1"},
        },
    )
    client = _client(session)
    ref = client.create_playlist(
        name="My Set",
        description="desc",
        public=False,
    )
    assert isinstance(ref, SpotifyPlaylistRef)
    assert ref.id == "pl-1"
    assert ref.url == "https://open.spotify.com/playlist/pl-1"


def test_429_with_retry_after_retries_then_succeeds() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _Resp(429, headers={"Retry-After": "0"}),
        _Resp(200, {"id": "x", "name": "n", "duration_ms": 0, "external_ids": {}, "artists": []}),
    ]
    slept: list[float] = []
    client = _client(session, sleep=lambda s: slept.append(s))
    client.get_track("x")
    assert slept and slept[0] == 0.0


def test_429_persistent_raises_rate_limited() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(429, headers={"Retry-After": "0"})
    client = _client(session, sleep=lambda _: None)
    with pytest.raises(SpotifyRateLimitedError):
        client.get_track("x")


def test_5xx_retries_once_then_raises() -> None:
    session = MagicMock()
    session.request.side_effect = [
        _Resp(503),
        _Resp(503),
    ]
    client = _client(session, sleep=lambda _: None)
    with pytest.raises(SpotifyApiError):
        client.get_track("x")


def test_401_propagates_as_not_authorized() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(401, {"error": "expired"})
    client = _client(session)
    with pytest.raises(SpotifyNotAuthorizedError):
        client.get_track("x")


def test_404_propagates_as_not_found() -> None:
    from collector.curation import SpotifyNotFoundError

    session = MagicMock()
    session.request.return_value = _Resp(404, {"error": "not found"})
    client = _client(session)
    with pytest.raises(SpotifyNotFoundError):
        client.get_track("x")


def test_403_insufficient_scope_propagates() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(
        403,
        {"error": {"message": "Insufficient client scope"}},
    )
    client = _client(session)
    with pytest.raises(SpotifyScopeInsufficientError):
        client.set_cover("pl-1", b"jpeg-bytes")


def test_replace_tracks_uses_put() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(200, {})
    client = _client(session)
    client.replace_tracks("pl-1", ["spotify:track:a", "spotify:track:b"])
    _, kwargs = session.request.call_args
    method = kwargs.get("method")
    url = kwargs.get("url")
    assert method == "PUT"
    assert url.endswith("playlists/pl-1/items")


def test_append_tracks_uses_post() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(201, {})
    client = _client(session)
    client.append_tracks("pl-1", ["spotify:track:c"])
    _, kwargs = session.request.call_args
    method = kwargs.get("method")
    assert method == "POST"


def test_set_cover_base64_encodes_and_sends() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(202)
    client = _client(session)
    client.set_cover("pl-1", b"\xff\xd8\xff\xe0jpeg-bytes")
    _, kwargs = session.request.call_args
    body = kwargs.get("data")
    assert isinstance(body, (bytes, str))
    # base64-encoded JPEG bytes start with /9j when source is JPEG
    assert b"/9j" in (body if isinstance(body, bytes) else body.encode())


def test_get_playlist_name() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(200, {"name": "My Set"})
    client = _client(session)
    assert client.get_playlist_name("pl-1") == "My Set"
    _, kwargs = session.request.call_args
    assert "playlists/pl-1" in kwargs.get("url")


def test_get_playlist_tracks_paginates_and_filters() -> None:
    page1 = _Resp(
        200,
        {
            "items": [
                {
                    "track": {
                        "id": "a",
                        "name": "A",
                        "duration_ms": 1000,
                        "external_ids": {"isrc": "I1"},
                        "artists": [{"id": "x", "name": "Art"}],
                    }
                },
                {"track": None},  # removed → skip
                {"track": {"id": None, "is_local": True, "name": "Local"}},  # skip
                {"track": {"id": "e", "type": "episode", "name": "Ep"}},  # skip
            ],
            "next": "http://next",
        },
    )
    page2 = _Resp(
        200,
        {
            "items": [
                {
                    "item": {  # Feb 2026 key
                        "id": "b",
                        "name": "B",
                        "duration_ms": 2000,
                        "external_ids": {},
                        "artists": [],
                    }
                },
            ],
            "next": None,
        },
    )
    session = MagicMock()
    session.request.side_effect = [page1, page2]
    client = _client(session)
    tracks = client.get_playlist_tracks("pl-1", limit=500)
    assert [t.id for t in tracks] == ["a", "b"]
    assert tracks[0].isrc == "I1"
    assert tracks[0].artists[0].name == "Art"


def test_get_playlist_tracks_respects_limit() -> None:
    page = _Resp(
        200,
        {
            "items": [
                {
                    "track": {
                        "id": "a",
                        "name": "A",
                        "duration_ms": 1,
                        "external_ids": {},
                        "artists": [],
                    }
                },
                {
                    "track": {
                        "id": "b",
                        "name": "B",
                        "duration_ms": 1,
                        "external_ids": {},
                        "artists": [],
                    }
                },
                {
                    "track": {
                        "id": "c",
                        "name": "C",
                        "duration_ms": 1,
                        "external_ids": {},
                        "artists": [],
                    }
                },
            ],
            "next": "http://next",
        },
    )
    session = MagicMock()
    session.request.return_value = page
    client = _client(session)
    tracks = client.get_playlist_tracks("pl-1", limit=2)
    assert [t.id for t in tracks] == ["a", "b"]


def _sent(session: MagicMock) -> tuple[str, str, dict]:
    import json

    _, kwargs = session.request.call_args
    return kwargs["method"], kwargs["url"], json.loads(kwargs["data"])


def test_get_playlist_uris_follows_next_and_keeps_null_tracks() -> None:
    page1 = _Resp(
        200,
        {
            "items": [
                {"track": {"uri": "spotify:track:a"}},
                {"track": None},
                {"track": {"uri": "spotify:local:x"}},
            ],
            "next": "https://api.spotify.com/v1/next-page",
        },
    )
    page2 = _Resp(200, {"items": [{"item": {"uri": "spotify:track:b"}}], "next": None})
    session = MagicMock()
    session.request.side_effect = [page1, page2]
    uris = _client(session).get_playlist_uris("pl-1")
    assert uris == ["spotify:track:a", None, "spotify:local:x", "spotify:track:b"]
    first, second = session.request.call_args_list
    assert first.kwargs["method"] == "GET"
    assert first.kwargs["url"] == ("https://api.spotify.com/v1/playlists/pl-1/items?limit=100")
    assert second.kwargs["url"] == "https://api.spotify.com/v1/next-page"


def test_add_tracks_at_posts_uris_with_position() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(201, {})
    _client(session).add_tracks_at("pl-1", ["spotify:track:a"], 3)
    method, url, body = _sent(session)
    assert method == "POST"
    assert url == "https://api.spotify.com/v1/playlists/pl-1/items"
    assert body == {"uris": ["spotify:track:a"], "position": 3}


def test_remove_tracks_deletes_by_uri() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(200, {})
    _client(session).remove_tracks("pl-1", ["spotify:track:a", "spotify:track:b"])
    method, url, body = _sent(session)
    assert method == "DELETE"
    assert url == "https://api.spotify.com/v1/playlists/pl-1/items"
    assert body == {"items": [{"uri": "spotify:track:a"}, {"uri": "spotify:track:b"}]}


def test_move_range_puts_single_item_reorder() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(200, {})
    _client(session).move_range("pl-1", 5, 0)
    method, url, body = _sent(session)
    assert method == "PUT"
    assert url == "https://api.spotify.com/v1/playlists/pl-1/items"
    assert body == {"range_start": 5, "insert_before": 0, "range_length": 1}


def test_create_playlist_posts_to_me_playlists() -> None:
    # Feb 2026: POST /users/{id}/playlists was removed (400) — /me/playlists only.
    session = MagicMock()
    session.request.return_value = _Resp(201, {"id": "pl-1", "external_urls": {}})
    _client(session).create_playlist(name="n", description=None, public=True)
    method, url, _ = _sent(session)
    assert method == "POST"
    assert url == "https://api.spotify.com/v1/me/playlists"


def test_400_error_carries_spotify_message() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(400, {"error": {"status": 400, "message": "Bad thing"}})
    with pytest.raises(SpotifyApiError, match="Spotify 400: Bad thing"):
        _client(session).get_track("x")


def test_playlist_description_newlines_are_flattened() -> None:
    session = MagicMock()
    session.request.return_value = _Resp(201, {"id": "pl-1", "external_urls": {}})
    client = _client(session)
    client.create_playlist(name="n", description="Line one.\nLine two.", public=True)
    assert _sent(session)[2]["description"] == "Line one. Line two."
    client.update_playlist(spotify_playlist_id="pl-1", name="n", description="a\n\nb", public=True)
    assert _sent(session)[2]["description"] == "a b"
