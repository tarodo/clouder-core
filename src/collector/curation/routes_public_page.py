"""Admin routes of the public page: settings, episodes, preview, publish."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from collector.public_page.model import EpisodeIn, PageLineIn, PageSettingsIn, page_digest
from collector.public_page.publish import check
from collector.public_page.render import ASSETS_DIGEST
from collector.public_page.repository import EpisodeRow, PublicPageRepository

from . import EpisodeNotFoundError, PageLineNotFoundError, deps, utc_now
from .http import _json_response, _no_content, _parse_body, _require_admin

Handler = Callable[[Any, PublicPageRepository, str, str], dict[str, Any]]


def _owner_only(handler: Handler) -> Handler:
    @functools.wraps(handler)
    def guarded(event, repo: PublicPageRepository, user_id: str, correlation_id: str):
        _require_admin(event)
        repo.ensure_owner(user_id)
        return handler(event, repo, user_id, correlation_id)

    return guarded


def _episode_dict(row: EpisodeRow) -> dict[str, Any]:
    video = row.youtube_video_id
    return {
        "playlist_id": row.playlist_id,
        "playlist_name": row.playlist_name,
        "number": row.number,
        "date": row.date.isoformat(),
        "title_ru": row.title_ru,
        "title_en": row.title_en,
        "picked_from": row.picked_from,
        "youtube_url": f"https://www.youtube.com/watch?v={video}" if video else None,
        "track_count": row.track_count,
    }


def _state(repo: PublicPageRepository, user_id: str, correlation_id: str) -> dict[str, Any]:
    page = repo.get_page(user_id)
    data = repo.load(user_id)
    episodes = repo.list_episodes(user_id)
    report = check(data, page)
    published = page.last_published_at if page else None
    return _json_response(
        200,
        {
            "settings": (page.settings or None) if page else None,
            "episodes": [_episode_dict(e) for e in episodes],
            "next_number": max((e.number for e in episodes), default=0) + 1,
            "url": deps._public_page_url(),
            "last_published_at": published.isoformat() if published else None,
            "changed": bool(
                page and published and page.published_digest != page_digest(data, ASSETS_DIGEST)
            ),
            **asdict(report),
            "correlation_id": correlation_id,
        },
        correlation_id,
    )


@_owner_only
def _handle_get_public_page(event, repo, user_id, correlation_id):
    return _state(repo, user_id, correlation_id)


@_owner_only
def _handle_save_public_page(event, repo, user_id, correlation_id):
    settings = PageSettingsIn.model_validate(_parse_body(event))
    repo.save_settings(user_id, settings.model_dump(), utc_now())
    return _state(repo, user_id, correlation_id)


@_owner_only
def _handle_preview_public_page(event, repo, user_id, correlation_id):
    url, report = deps._public_page_publisher(repo).preview(user_id)
    return _json_response(
        200, {"url": url, **asdict(report), "correlation_id": correlation_id}, correlation_id
    )


@_owner_only
def _handle_publish_public_page(event, repo, user_id, correlation_id):
    now = utc_now()
    url, report = deps._public_page_publisher(repo).publish(user_id, now)
    return _json_response(
        200,
        {
            "url": url,
            "warnings": asdict(report)["warnings"],
            "last_published_at": now.isoformat(),
            "correlation_id": correlation_id,
        },
        correlation_id,
    )


@_owner_only
def _handle_save_episode(event, repo, user_id, correlation_id):
    playlist_id = event["pathParameters"]["id"]
    episode = EpisodeIn.model_validate(_parse_body(event))
    repo.save_episode(user_id, playlist_id, episode, utc_now())
    deps._request_page_notes(user_id)
    row = next(e for e in repo.list_episodes(user_id) if e.playlist_id == playlist_id)
    return _json_response(
        200, {**_episode_dict(row), "correlation_id": correlation_id}, correlation_id
    )


@_owner_only
def _handle_delete_episode(event, repo, user_id, correlation_id):
    if not repo.delete_episode(user_id, event["pathParameters"]["id"]):
        raise EpisodeNotFoundError("This playlist isn't an episode.")
    return _no_content(correlation_id)


@_owner_only
def _handle_list_page_lines(event, repo, user_id, correlation_id):
    items = [asdict(line) for line in repo.notes.list_lines(user_id)]
    return _json_response(200, {"items": items, "correlation_id": correlation_id}, correlation_id)


@_owner_only
def _handle_save_page_line(event, repo, user_id, correlation_id):
    path = event["pathParameters"]
    body = PageLineIn.model_validate(_parse_body(event))
    line_id = (user_id, path["kind"], path["id"])
    if "ru" in body.model_fields_set:
        line = repo.notes.save_line(*line_id, body.ru or None, body.hidden, utc_now())
    else:
        line = repo.notes.hide_line(*line_id, body.hidden, utc_now())
    if line is None:
        raise PageLineNotFoundError("The page doesn't show this description.")
    return _json_response(200, {**asdict(line), "correlation_id": correlation_id}, correlation_id)
