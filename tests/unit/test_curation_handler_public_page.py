"""Admin routes of the public page."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from collector.curation import PublicPageNotReadyError, PublicPageOwnedError, deps
from collector.curation_handler import lambda_handler
from collector.public_page.model import PageData, Text, page_digest
from collector.public_page.notes import LineRow
from collector.public_page.publish import Issue, Report
from collector.public_page.render import ASSETS_DIGEST
from collector.public_page.repository import EpisodeRow, PageRow

VID = "Q4L8aXnnhno"
WHEN = datetime(2026, 12, 30, 12, tzinfo=UTC)
DATA = PageData(Text("р", "e"), {}, (), ())
SETTINGS = {
    "tagline": {"ru": "Лучший DnB недели", "en": "The best DnB of the week"},
    "socials": {"youtube": "https://www.youtube.com/@x"},
    "themes": [None, None, None],
    "avatar": None,
}
EPISODE = {
    "number": 3,
    "date": "2026-12-26",
    "title_ru": "Выпуск",
    "title_en": "Episode",
    "picked_from": 500,
    "youtube_url": f"https://youtu.be/{VID}",
}
ROW = EpisodeRow("p1", "Week 50", 3, date(2026, 12, 26), "Выпуск", "Episode", 500, VID, 20)

ROUTES = [
    ("GET", "/admin/public-page", None),
    ("PUT", "/admin/public-page", SETTINGS),
    ("POST", "/admin/public-page/preview", None),
    ("POST", "/admin/public-page/publish", None),
    ("PUT", "/playlists/{id}/episode", EPISODE),
    ("DELETE", "/playlists/{id}/episode", None),
    ("GET", "/admin/public-page/lines", None),
    ("PUT", "/admin/public-page/lines/{kind}/{id}", {"ru": "Моё", "hidden": False}),
]
LINE = LineRow("artist", "a1", "Acid Lab", "Dark rollers.", "Моё", True, False)


@pytest.fixture
def repo(monkeypatch) -> MagicMock:
    fake = MagicMock()
    fake.get_page.return_value = PageRow(
        "u1", SETTINGS, WHEN, WHEN, page_digest(DATA, ASSETS_DIGEST)
    )
    fake.load.return_value = DATA
    fake.list_episodes.return_value = [ROW]
    fake.notes.list_lines.return_value = [LINE]
    fake.notes.save_line.return_value = LINE
    monkeypatch.setattr(deps, "create_default_public_page_repository", lambda: fake)
    return fake


@pytest.fixture
def publisher(monkeypatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(deps, "create_default_publisher", lambda repo: fake)
    monkeypatch.setattr(
        deps, "get_public_page_settings", lambda: SimpleNamespace(url="https://example.com")
    )
    return fake


@pytest.fixture
def requested(monkeypatch) -> list[str]:
    """Users whose track notes were asked for."""
    asked: list[str] = []
    monkeypatch.setattr(deps, "_request_page_notes", asked.append, raising=False)
    return asked


@pytest.fixture(autouse=True)
def _wired(repo, publisher, requested):
    pass


def _call(method: str, route: str, body=None, *, admin: bool = True) -> tuple[int, dict]:
    response = lambda_handler(
        {
            "requestContext": {
                "routeKey": f"{method} {route}",
                "authorizer": {"lambda": {"user_id": "u1", "is_admin": admin}},
            },
            "headers": {"x-correlation-id": "c"},
            "pathParameters": {"id": "p1", "kind": "artist"},
            "body": json.dumps(body) if body is not None else None,
        },
        None,
    )
    return response["statusCode"], json.loads(response["body"] or "{}")


@pytest.mark.parametrize(("method", "route", "body"), ROUTES)
def test_only_admins(repo, publisher, method, route, body) -> None:
    status, answer = _call(method, route, body, admin=False)
    assert (status, answer["error_code"]) == (403, "admin_required")
    assert repo.mock_calls == [] and publisher.mock_calls == []


@pytest.mark.parametrize(("method", "route", "body"), ROUTES)
def test_only_the_owner_of_the_site(repo, publisher, method, route, body) -> None:
    repo.ensure_owner.side_effect = PublicPageOwnedError
    status, answer = _call(method, route, body)
    assert (status, answer["error_code"]) == (403, "public_page_owned")
    repo.save_episode.assert_not_called()
    repo.save_settings.assert_not_called()
    repo.delete_episode.assert_not_called()
    repo.notes.save_line.assert_not_called()
    assert publisher.mock_calls == []


def test_state() -> None:
    status, answer = _call("GET", "/admin/public-page")
    assert status == 200
    assert answer["settings"] == SETTINGS
    assert answer["episodes"] == [
        {
            **EPISODE,
            "youtube_url": f"https://www.youtube.com/watch?v={VID}",
            "playlist_id": "p1",
            "playlist_name": "Week 50",
            "track_count": 20,
        }
    ]
    assert answer["next_number"] == 4
    assert answer["url"] == "https://example.com/"
    assert answer["last_published_at"] == "2026-12-30T12:00:00+00:00"
    assert answer["changed"] is False
    assert [p["code"] for p in answer["problems"]] == ["no_episode"]
    assert answer["warnings"] == []


def test_state_before_anything_was_saved(repo) -> None:
    repo.get_page.return_value = None
    repo.list_episodes.return_value = []
    _, answer = _call("GET", "/admin/public-page")
    assert answer["settings"] is None and answer["next_number"] == 1
    assert answer["last_published_at"] is None and answer["changed"] is False


def test_state_tells_about_changes_since_the_last_update(repo) -> None:
    repo.load.return_value = PageData(Text("новый", "new"), {}, (), ())
    assert _call("GET", "/admin/public-page")[1]["changed"] is True


def test_settings_are_saved_and_returned(repo) -> None:
    status, answer = _call("PUT", "/admin/public-page", SETTINGS)
    assert status == 200 and answer["settings"] == SETTINGS
    assert repo.save_settings.call_args.args[:2] == ("u1", SETTINGS)
    bad = SETTINGS | {"socials": {"instagram": "http://evil.com"}}
    status, answer = _call("PUT", "/admin/public-page", bad)
    assert status == 422 and "instagram" in answer["message"]


def test_preview(publisher) -> None:
    publisher.preview.return_value = (
        "https://example.com/_preview/t/",
        Report([Issue("no_episode", "none")], [Issue("w", "warn")]),
    )
    status, answer = _call("POST", "/admin/public-page/preview")
    assert status == 200 and answer["url"] == "https://example.com/_preview/t/"
    assert answer["problems"] == [{"code": "no_episode", "message": "none"}]
    assert answer["warnings"] == [{"code": "w", "message": "warn"}]


def test_publish(publisher) -> None:
    publisher.publish.return_value = ("https://example.com/", Report([], [Issue("w", "warn")]))
    status, answer = _call("POST", "/admin/public-page/publish")
    assert status == 200 and answer["url"] == "https://example.com/"
    assert answer["warnings"] == [{"code": "w", "message": "warn"}] and answer["last_published_at"]


def test_publish_lists_the_problems(publisher) -> None:
    problems = [{"code": "episode_no_video", "message": "Episode 03: add the YouTube link."}]
    publisher.publish.side_effect = PublicPageNotReadyError(problems)
    status, answer = _call("POST", "/admin/public-page/publish")
    assert (status, answer["error_code"]) == (422, "public_page_not_ready")
    assert answer["problems"] == problems


def test_an_episode_is_saved(repo) -> None:
    status, answer = _call("PUT", "/playlists/{id}/episode", EPISODE)
    assert status == 200 and answer["playlist_id"] == "p1" and answer["number"] == 3
    user, playlist, episode = repo.save_episode.call_args.args[:3]
    assert (user, playlist, episode.youtube_video_id) == ("u1", "p1", VID)


def test_a_wrong_video_link_is_refused(repo) -> None:
    bad = EPISODE | {"youtube_url": "https://vimeo.com/1"}
    status, answer = _call("PUT", "/playlists/{id}/episode", bad)
    assert status == 422 and "YouTube" in answer["message"]
    repo.save_episode.assert_not_called()


def test_an_episode_is_unmarked(repo) -> None:
    repo.delete_episode.return_value = True
    assert _call("DELETE", "/playlists/{id}/episode")[0] == 204
    repo.delete_episode.return_value = False
    status, answer = _call("DELETE", "/playlists/{id}/episode")
    assert (status, answer["error_code"]) == (404, "episode_not_found")


def test_an_environment_without_the_site_answers_503(monkeypatch) -> None:
    monkeypatch.undo()
    fake = MagicMock()
    monkeypatch.setattr(deps, "create_default_public_page_repository", lambda: fake)
    for name in ("PUBLIC_PAGE_BUCKET", "PUBLIC_PAGE_DISTRIBUTION_ID", "PUBLIC_PAGE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    from collector.settings import get_public_page_settings

    get_public_page_settings.cache_clear()
    status, answer = _call("POST", "/admin/public-page/publish")
    assert (status, answer["error_code"]) == (503, "public_page_not_configured")


def test_saving_an_episode_asks_for_its_notes(repo, requested) -> None:
    assert _call("PUT", "/playlists/{id}/episode", EPISODE)[0] == 200
    assert requested == ["u1"]
    repo.save_episode.side_effect = RuntimeError("down")
    _call("PUT", "/playlists/{id}/episode", EPISODE)
    assert requested == ["u1"]


def test_lines_are_listed_and_edited(repo) -> None:
    status, answer = _call("GET", "/admin/public-page/lines")
    line = {
        "kind": "artist",
        "id": "a1",
        "name": "Acid Lab",
        "en": "Dark rollers.",
        "ru": "Моё",
        "edited": True,
        "hidden": False,
    }
    assert (status, answer["items"]) == (200, [line])

    route = "/admin/public-page/lines/{kind}/{id}"
    status, answer = _call("PUT", route, {"ru": "  Моё ", "hidden": True})
    assert status == 200 and {k: answer[k] for k in line} == line
    assert repo.notes.save_line.call_args.args[:5] == ("u1", "artist", "p1", "Моё", True)
    _call("PUT", route, {"ru": " ", "hidden": False})
    assert repo.notes.save_line.call_args.args[3] is None

    # Without a text only the switch changes: the screen may not know the latest one.
    repo.notes.reset_mock()
    repo.notes.hide_line.return_value = LINE
    assert _call("PUT", route, {"hidden": True})[0] == 200
    assert repo.notes.hide_line.call_args.args[:4] == ("u1", "artist", "p1", True)
    repo.notes.save_line.assert_not_called()


def test_a_line_is_short_and_must_be_on_the_page(repo) -> None:
    route = "/admin/public-page/lines/{kind}/{id}"
    assert _call("PUT", route, {"ru": "Я" * 201, "hidden": False})[0] == 422
    assert _call("PUT", route, {"ru": "Я"})[0] == 422
    assert _call("PUT", route, {})[0] == 422
    repo.notes.save_line.assert_not_called()
    repo.notes.save_line.return_value = None
    status, answer = _call("PUT", route, {"ru": "Я", "hidden": False})
    assert (status, answer["error_code"]) == (404, "page_line_not_found")
