"""Storage of the public page: its settings and which playlists are episodes.

Tenancy: every method takes user_id and includes it in WHERE. `PgClient` returns
dates, timestamps and JSON as strings, so rows are parsed here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from collector.curation import (
    EpisodeNumberTakenError,
    InvalidStateError,
    PlaylistNotFoundError,
    PublicPageOwnedError,
)
from collector.data_api import DataAPIClient, create_default_data_api_client
from collector.settings import get_data_api_settings

from .model import Episode, EpisodeIn, PageData, Text, Theme, Track, track_title

# Changes made in CLOUDER that a linked playlist doesn't have yet.
_DRIFT_SQL = """(p.spotify_playlist_id IS NOT NULL AND p.needs_republish
        OR p.ytmusic_playlist_id IS NOT NULL AND p.ytmusic_needs_republish) AS needs_republish"""

_EPISODES_SQL = f"""
SELECT e.playlist_id, p.name AS playlist_name, e.number, e.episode_date, e.title_ru, e.title_en,
       e.picked_from, e.youtube_video_id, p.spotify_playlist_id, p.ytmusic_playlist_id,
       {_DRIFT_SQL},
       (SELECT COUNT(*) FROM playlist_tracks pt WHERE pt.playlist_id = e.playlist_id) AS track_count
FROM playlist_episodes e
JOIN playlists p ON p.id = e.playlist_id AND p.deleted_at IS NULL
WHERE e.user_id = :user_id
ORDER BY e.number DESC
"""

_TRACKS_SQL = """
SELECT pt.playlist_id, t.title, t.mix_name, t.spotify_id, t.length_ms,
       v.vendor_track_id AS video_id,
       (SELECT string_agg(a.name, ', ' ORDER BY ta.role, a.name)
        FROM clouder_track_artists ta JOIN clouder_artists a ON a.id = ta.artist_id
        WHERE ta.track_id = t.id) AS artists
FROM playlist_episodes e
JOIN playlist_tracks pt ON pt.playlist_id = e.playlist_id
JOIN clouder_tracks t ON t.id = pt.track_id
LEFT JOIN vendor_track_map v ON v.clouder_track_id = t.id AND v.vendor = 'ytmusic'
WHERE e.user_id = :user_id
ORDER BY pt.playlist_id, pt.position
"""


@dataclass(frozen=True)
class PageRow:
    user_id: str
    settings: dict[str, Any]
    updated_at: datetime
    last_published_at: datetime | None
    published_digest: str | None


@dataclass(frozen=True)
class EpisodeRow:
    playlist_id: str
    playlist_name: str
    number: int
    date: date
    title_ru: str
    title_en: str
    picked_from: int | None
    youtube_video_id: str | None
    track_count: int


def _utc(value: Any) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _int(value: Any) -> int | None:
    return None if value is None else int(value)


def _text(value: dict[str, str] | None) -> Text:
    return Text(ru=(value or {}).get("ru", ""), en=(value or {}).get("en", ""))


class PublicPageRepository:
    def __init__(self, data_api: DataAPIClient) -> None:
        self._data_api = data_api

    def get_page(self, user_id: str) -> PageRow | None:
        rows = self._data_api.execute(
            "SELECT user_id, settings, updated_at, last_published_at, published_digest"
            " FROM public_pages WHERE user_id = :user_id",
            {"user_id": user_id},
        )
        if not rows:
            return None
        row = rows[0]
        settings = row["settings"]
        return PageRow(
            user_id=row["user_id"],
            settings=json.loads(settings) if isinstance(settings, str) else settings,
            updated_at=_utc(row["updated_at"]),
            last_published_at=(
                _utc(row["last_published_at"]) if row["last_published_at"] is not None else None
            ),
            published_digest=row["published_digest"],
        )

    def ensure_owner(self, user_id: str) -> None:
        """There is one site: whoever saved it first keeps it."""
        if self._data_api.execute(
            "SELECT 1 AS taken FROM public_pages WHERE user_id <> :user_id", {"user_id": user_id}
        ):
            raise PublicPageOwnedError

    def save_settings(self, user_id: str, settings: dict[str, Any], now: datetime) -> None:
        for theme in settings["themes"]:
            if theme and not self._is_master(user_id, theme["playlist_id"]):
                raise InvalidStateError("A theme must be a master playlist.")
        self._write_page(
            """
            INSERT INTO public_pages (user_id, settings, updated_at)
            VALUES (:user_id, :settings, :now)
            ON CONFLICT (user_id) DO UPDATE
            SET settings = EXCLUDED.settings, updated_at = EXCLUDED.updated_at
            """,
            {"user_id": user_id, "settings": settings, "now": now},
        )

    def mark_published(self, user_id: str, digest: str, now: datetime) -> None:
        self._write_page(
            """
            INSERT INTO public_pages (user_id, published_digest, last_published_at, updated_at)
            VALUES (:user_id, :digest, :now, :now)
            ON CONFLICT (user_id) DO UPDATE
            SET published_digest = EXCLUDED.published_digest,
                last_published_at = EXCLUDED.last_published_at
            """,
            {"user_id": user_id, "digest": digest, "now": now},
        )

    def list_episodes(self, user_id: str) -> list[EpisodeRow]:
        return [
            EpisodeRow(
                playlist_id=r["playlist_id"],
                playlist_name=r["playlist_name"],
                number=int(r["number"]),
                date=_date(r["episode_date"]),
                title_ru=r["title_ru"],
                title_en=r["title_en"],
                picked_from=_int(r["picked_from"]),
                youtube_video_id=r["youtube_video_id"],
                track_count=int(r["track_count"]),
            )
            for r in self._data_api.execute(_EPISODES_SQL, {"user_id": user_id})
        ]

    def save_episode(
        self, user_id: str, playlist_id: str, episode: EpisodeIn, now: datetime
    ) -> None:
        if self._is_master(user_id, playlist_id):
            raise InvalidStateError("A master playlist can't be an episode.")
        try:
            self._data_api.execute(
                """
                INSERT INTO playlist_episodes (playlist_id, user_id, number, episode_date,
                    title_ru, title_en, picked_from, youtube_video_id, created_at, updated_at)
                VALUES (:playlist_id, :user_id, :number, :episode_date,
                    :title_ru, :title_en, :picked_from, :video_id, :now, :now)
                ON CONFLICT (playlist_id) DO UPDATE
                SET number = EXCLUDED.number, episode_date = EXCLUDED.episode_date,
                    title_ru = EXCLUDED.title_ru, title_en = EXCLUDED.title_en,
                    picked_from = EXCLUDED.picked_from,
                    youtube_video_id = EXCLUDED.youtube_video_id,
                    updated_at = EXCLUDED.updated_at
                """,
                {
                    "playlist_id": playlist_id,
                    "user_id": user_id,
                    "number": episode.number,
                    "episode_date": episode.date,
                    "title_ru": episode.title_ru,
                    "title_en": episode.title_en,
                    "picked_from": episode.picked_from,
                    "video_id": episode.youtube_video_id,
                    "now": now,
                },
            )
        except Exception as exc:
            if "uq_playlist_episodes_user_number" in str(exc):
                raise EpisodeNumberTakenError(
                    f"Episode {episode.number} is another playlist."
                ) from exc
            raise

    def delete_episode(self, user_id: str, playlist_id: str) -> bool:
        return bool(
            self._data_api.execute(
                "DELETE FROM playlist_episodes"
                " WHERE playlist_id = :playlist_id AND user_id = :user_id RETURNING playlist_id",
                {"playlist_id": playlist_id, "user_id": user_id},
            )
        )

    def load(self, user_id: str) -> PageData:
        """Everything the page shows, newest episode first."""
        page = self.get_page(user_id)
        settings = page.settings if page else {}
        tracks: dict[str, list[Track]] = defaultdict(list)
        for r in self._data_api.execute(_TRACKS_SQL, {"user_id": user_id}):
            tracks[r["playlist_id"]].append(
                Track(
                    title=track_title(r["title"], r["mix_name"]),
                    artists=r["artists"] or "",
                    spotify_id=r["spotify_id"],
                    video_id=r["video_id"],
                    length_ms=_int(r["length_ms"]),
                )
            )
        episodes = tuple(
            Episode(
                playlist_id=r["playlist_id"],
                playlist_name=r["playlist_name"],
                number=int(r["number"]),
                date=_date(r["episode_date"]),
                title=Text(ru=r["title_ru"], en=r["title_en"]),
                picked_from=_int(r["picked_from"]),
                youtube_video_id=r["youtube_video_id"],
                spotify_playlist_id=r["spotify_playlist_id"],
                ytmusic_playlist_id=r["ytmusic_playlist_id"],
                needs_republish=bool(r["needs_republish"]),
                tracks=tuple(tracks[r["playlist_id"]]),
            )
            for r in self._data_api.execute(_EPISODES_SQL, {"user_id": user_id})
        )
        themes = (self._theme(user_id, t) for t in settings.get("themes", []) if t)
        return PageData(
            tagline=_text(settings.get("tagline")),
            socials=settings.get("socials", {}),
            themes=tuple(t for t in themes if t),
            episodes=episodes,
            avatar=settings.get("avatar"),
        )

    def _theme(self, user_id: str, theme: dict[str, Any]) -> Theme | None:
        row = self._playlist(user_id, theme["playlist_id"])
        if row is None or not row["is_master"]:
            return None  # deleted or demoted since: the publish checks report the empty slot
        return Theme(
            playlist_id=theme["playlist_id"],
            name=theme["name"],
            color=theme["color"],
            description=_text(theme["description"]),
            spotify_playlist_id=row["spotify_playlist_id"],
            ytmusic_playlist_id=row["ytmusic_playlist_id"],
            needs_republish=bool(row["needs_republish"]),
        )

    def _playlist(self, user_id: str, playlist_id: str) -> dict[str, Any] | None:
        rows = self._data_api.execute(
            f"SELECT p.is_master, p.spotify_playlist_id, p.ytmusic_playlist_id, {_DRIFT_SQL}"
            " FROM playlists p WHERE p.id = :id AND p.user_id = :user_id AND p.deleted_at IS NULL",
            {"id": playlist_id, "user_id": user_id},
        )
        return rows[0] if rows else None

    def _is_master(self, user_id: str, playlist_id: str) -> bool:
        row = self._playlist(user_id, playlist_id)
        if row is None:
            raise PlaylistNotFoundError("playlist not found")
        return bool(row["is_master"])

    def _write_page(self, sql: str, params: dict[str, Any]) -> None:
        try:
            self._data_api.execute(sql, params)
        except Exception as exc:
            if "uq_public_pages_singleton" in str(exc):
                raise PublicPageOwnedError from exc
            raise


def create_default_public_page_repository() -> PublicPageRepository | None:
    settings = get_data_api_settings()
    if not settings.is_configured:
        return None
    return PublicPageRepository(
        create_default_data_api_client(
            resource_arn=str(settings.aurora_cluster_arn),
            secret_arn=str(settings.aurora_secret_arn),
            database=settings.aurora_database,
        )
    )
