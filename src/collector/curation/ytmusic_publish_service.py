"""Publish orchestration for the YouTube Music target.

Mirror of PlaylistsPublishService. Matched video_ids come from
fetch_ytmusic_status; unmatched tracks are skipped with reason
'no_ytmusic_match'. Existing playlists are synced incrementally: membership
delta plus a minimal-move reorder pass so YouTube order matches CLOUDER. Cover
is best-effort via playlistImages.insert, falling back to update when the
playlist already has one — a failure flags cover_failed and never blocks the
publish.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from collector.logging_utils import log_event

from . import (
    ConfirmOverwriteRequiredError,
    NothingToPublishError,
    PlaylistNotFoundError,
    YtmusicApiError,
    YtmusicNotFoundError,
)
from .spotify_playlist_sync import plan_min_moves

_YTMUSIC_PLAYLIST_URL = "https://music.youtube.com/playlist?list={}"


@dataclass(frozen=True)
class YtmusicPublishResult:
    ytmusic_playlist_id: str
    ytmusic_url: str | None
    skipped: list[dict]
    published_at: str
    cover_failed: bool = False


class YtmusicPublishService:
    def __init__(
        self,
        *,
        repo,
        ytmusic_client,
        storage=None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repo
        self._yt = ytmusic_client
        self._storage = storage
        self._now = now

    def publish(
        self,
        *,
        user_id: str,
        playlist_id: str,
        confirm_overwrite: bool,
        treat_404_as_orphan: bool = True,
    ) -> YtmusicPublishResult:
        playlist = self._repo.get(user_id=user_id, playlist_id=playlist_id)
        if playlist is None:
            raise PlaylistNotFoundError()

        if playlist.ytmusic_playlist_id and not confirm_overwrite:
            raise ConfirmOverwriteRequiredError(
                "Playlist already published to YouTube Music — pass "
                "confirm_overwrite=true to replace"
            )

        rows, _total = self._repo.list_tracks(
            user_id=user_id, playlist_id=playlist_id, limit=10_000, offset=0
        )
        statuses = self._repo.fetch_ytmusic_status([r.track_id for r in rows])

        video_ids: list[str] = []
        skipped: list[dict] = []
        for r in rows:
            st = statuses.get(r.track_id)
            if st is not None and st.status == "matched" and st.video_id:
                video_ids.append(st.video_id)
            else:
                skipped.append(
                    {"track_id": r.track_id, "title": r.title, "reason": "no_ytmusic_match"}
                )
        if not video_ids:
            raise NothingToPublishError("Playlist has no matched YouTube Music tracks")

        privacy = "PUBLIC"  # playlists are always published public

        log_event(
            "INFO",
            "ytmusic_publish_started",
            user_id=user_id,
            playlist_id=playlist_id,
            first_time=not bool(playlist.ytmusic_playlist_id),
            track_count=len(video_ids),
        )

        target_id = playlist.ytmusic_playlist_id
        existing: list[dict] | None = None
        if target_id:
            try:
                self._yt.edit_meta(
                    playlist_id=target_id,
                    name=playlist.name,
                    description=playlist.description,
                    privacy=privacy,
                )
                existing = self._yt.get_existing_items(target_id)
            except YtmusicNotFoundError as exc:
                if not treat_404_as_orphan:
                    raise YtmusicApiError(str(exc)) from exc
                log_event(
                    "WARNING",
                    "ytmusic_publish_orphan_recreated",
                    user_id=user_id,
                    playlist_id=playlist_id,
                    old_ytmusic_playlist_id=target_id,
                )
                target_id = None

        if not target_id:
            target_id = self._yt.create_playlist(
                name=playlist.name, description=playlist.description, privacy=privacy
            )
            self._yt.add_items(target_id, video_ids)
        else:
            # Incremental sync — touch only the delta. Each playlistItems
            # insert/delete/update costs 50 YouTube quota units.
            # ponytail: synchronous publish; listing ~50 pages at 5000 tracks nears the 29 s API budget — move to an SQS worker + status polling when masters get there.
            video_ids = list(dict.fromkeys(video_ids))  # plan_min_moves needs unique targets
            existing_items = existing or []
            desired = set(video_ids)
            present = {it["videoId"] for it in existing_items}
            seen: set[str] = set()
            to_remove: list[str] = []
            for it in existing_items:
                # Drop videos no longer wanted and extra copies (keep the first).
                if it["videoId"] not in desired or it["videoId"] in seen:
                    to_remove.append(it["itemId"])
                seen.add(it["videoId"])
            to_add = [v for v in video_ids if v not in present]
            if to_remove or to_add:
                self._yt.remove_items(target_id, to_remove)
                # Insert at the final index so no reorder moves are needed;
                # min() keeps YouTube from seeing an out-of-range position.
                cur = len(existing_items) - len(to_remove)
                positions = []
                for v in to_add:
                    positions.append(min(video_ids.index(v), cur))
                    cur += 1
                self._yt.add_items(target_id, to_add, positions)
            # Reorder pass. New items get YouTube-assigned itemIds, so re-fetch
            # once when membership changed; otherwise reuse what we already have.
            items_for_order = (
                self._yt.get_existing_items(target_id) if (to_add or to_remove) else existing_items
            )
            self._reorder_items(target_id, video_ids, items_for_order)

        cover_failed = False
        cover_key = getattr(playlist, "cover_s3_key", None)
        if cover_key and self._storage is not None:
            try:
                image_bytes = self._storage.read_cover_bytes(cover_key)
                self._yt.set_cover(target_id, image_bytes)
            except Exception as exc:
                cover_failed = True
                log_event(
                    "WARNING",
                    "ytmusic_publish_partial_fail",
                    user_id=user_id,
                    playlist_id=playlist_id,
                    stage="cover",
                    error_message=str(exc),
                    error_type=type(exc).__name__,
                )

        now = self._now()
        self._repo.set_ytmusic_publish_state(
            user_id=user_id,
            playlist_id=playlist_id,
            ytmusic_playlist_id=target_id,
            now=now,
        )
        log_event(
            "INFO",
            "ytmusic_publish_succeeded",
            user_id=user_id,
            playlist_id=playlist_id,
            ytmusic_playlist_id=target_id,
            skipped=len(skipped),
            cover_failed=cover_failed,
        )
        return YtmusicPublishResult(
            ytmusic_playlist_id=target_id,
            ytmusic_url=_YTMUSIC_PLAYLIST_URL.format(target_id),
            skipped=skipped,
            published_at=now.isoformat(),
            cover_failed=cover_failed,
        )

    def _reorder_items(self, target_id: str, desired_vids: list[str], items: list[dict]) -> None:
        """Fewest moves (plan_min_moves) so YouTube order matches desired_vids.
        ``work`` mirrors YouTube's post-move order; items not in desired_vids
        (skipped or unavailable videos) are never moved."""
        work = [(it["videoId"], it["itemId"]) for it in items]
        present = {w[0] for w in work}
        target = [v for v in desired_vids if v in present]  # YouTube may have dropped some
        for start, before in plan_min_moves([w[0] for w in work], target):
            index = before - 1 if before > start else before  # pop-then-insert index
            moved = work.pop(start)
            work.insert(index, moved)
            self._yt.move_item(target_id, moved[1], moved[0], index)
