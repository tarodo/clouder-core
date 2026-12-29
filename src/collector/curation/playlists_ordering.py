"""Master-merge and single-track move, mixed into PlaylistsRepository."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from collector.data_api import DataAPIClient

from . import InvalidStateError, PlaylistNotFoundError, PlaylistTrackLimitError
from .playlists_service import MAX_TRACKS_PER_MASTER, TrackPlacement


@dataclass(frozen=True)
class MergeResult:
    added_track_ids: list[str]
    skipped_track_ids: list[str]


class PlaylistOrderingMixin:
    _data_api: DataAPIClient

    def _mark_dirty_if_published(self, playlist_id: str, now: datetime, tx_id: str) -> None:
        raise NotImplementedError

    def _insert_tracks(
        self,
        playlist_id: str,
        track_ids: list[str],
        placement: TrackPlacement,
        now: datetime,
        tx_id: str,
    ) -> int:
        """Insert new tracks (caller already deduped and checked the cap) as one
        block at the top or the end. Returns the position right after the block."""
        n = len(track_ids)
        if placement == "top":
            start = 0
            if n:
                # (playlist_id, position) UNIQUE is DEFERRABLE INITIALLY DEFERRED.
                self._data_api.execute(
                    "UPDATE playlist_tracks SET position = position + :n WHERE playlist_id = :id",
                    {"id": playlist_id, "n": n},
                    transaction_id=tx_id,
                )
        else:
            max_rows = self._data_api.execute(
                "SELECT COALESCE(MAX(position), -1) AS max_pos "
                "FROM playlist_tracks WHERE playlist_id = :id",
                {"id": playlist_id},
                transaction_id=tx_id,
            )
            start = int(max_rows[0]["max_pos"]) + 1
        if n:
            self._data_api.batch_execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position, added_at) "
                "VALUES (:playlist_id, :track_id, :position, :now)",
                [
                    {"playlist_id": playlist_id, "track_id": t, "position": start + i, "now": now}
                    for i, t in enumerate(track_ids)
                ],
                transaction_id=tx_id,
            )
            self._mark_dirty_if_published(playlist_id, now, tx_id)
        return start + n

    # ponytail: no row lock; concurrent merge/move on one master fails at commit (deferred unique) with a 500 — add SELECT … FOR UPDATE on the master row if that ever happens.
    def merge_into_master(
        self,
        *,
        user_id: str,
        source_id: str,
        master_id: str,
        now: datetime,
        placement: TrackPlacement = "top",
    ) -> MergeResult:
        if source_id == master_id:
            raise InvalidStateError("Cannot merge a playlist into itself")
        with self._data_api.transaction() as tx_id:
            rows = self._data_api.execute(
                "SELECT id, is_master FROM playlists "
                "WHERE id IN (:a, :b) AND user_id = :u AND deleted_at IS NULL",
                {"a": source_id, "b": master_id, "u": user_id},
                transaction_id=tx_id,
            )
            flags = {r["id"]: bool(r["is_master"]) for r in rows}
            if len(flags) != 2:
                raise PlaylistNotFoundError()
            if not flags[master_id]:
                raise InvalidStateError("Target playlist is not a master")
            if flags[source_id]:
                raise InvalidStateError("A master cannot be merged into another master")

            src = [
                r["track_id"]
                for r in self._data_api.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id = :id ORDER BY position",
                    {"id": source_id},
                    transaction_id=tx_id,
                )
            ]
            in_master = {
                r["track_id"]
                for r in self._data_api.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id = :id",
                    {"id": master_id},
                    transaction_id=tx_id,
                )
            }
            added = [t for t in src if t not in in_master]
            skipped = [t for t in src if t in in_master]
            if added:
                if len(in_master) + len(added) > MAX_TRACKS_PER_MASTER:
                    raise PlaylistTrackLimitError(
                        f"Cannot exceed {MAX_TRACKS_PER_MASTER} tracks per playlist"
                    )
                self._insert_tracks(master_id, added, placement, now, tx_id)
            self._data_api.execute(
                "UPDATE playlists SET status = 'completed', updated_at = :now WHERE id = :id",
                {"id": source_id, "now": now},
                transaction_id=tx_id,
            )
            return MergeResult(added_track_ids=added, skipped_track_ids=skipped)

    # ponytail: no row lock; concurrent merge/move on one master fails at commit (deferred unique) with a 500 — add SELECT … FOR UPDATE on the master row if that ever happens.
    def move_track(
        self, *, user_id: str, playlist_id: str, track_id: str, position: int, now: datetime
    ) -> None:
        with self._data_api.transaction() as tx_id:
            if not self._data_api.execute(
                "SELECT 1 AS ok FROM playlists "
                "WHERE id = :id AND user_id = :user_id AND deleted_at IS NULL",
                {"id": playlist_id, "user_id": user_id},
                transaction_id=tx_id,
            ):
                raise PlaylistNotFoundError()
            pos_rows = self._data_api.execute(
                "SELECT position, (SELECT COUNT(*) FROM playlist_tracks WHERE playlist_id = :id)"
                " AS cnt FROM playlist_tracks WHERE playlist_id = :id AND track_id = :tid",
                {"id": playlist_id, "tid": track_id},
                transaction_id=tx_id,
            )
            if not pos_rows:
                raise PlaylistNotFoundError("Track not in playlist")
            old = int(pos_rows[0]["position"])
            new = max(0, min(position, int(pos_rows[0]["cnt"]) - 1))
            if new != old:
                lo, hi, step = (old + 1, new, -1) if old < new else (new, old - 1, 1)
                self._data_api.execute(
                    "UPDATE playlist_tracks SET position = position + :step "
                    "WHERE playlist_id = :id AND position BETWEEN :lo AND :hi",
                    {"id": playlist_id, "step": step, "lo": lo, "hi": hi},
                    transaction_id=tx_id,
                )
                self._data_api.execute(
                    "UPDATE playlist_tracks SET position = :new "
                    "WHERE playlist_id = :id AND track_id = :tid",
                    {"id": playlist_id, "new": new, "tid": track_id},
                    transaction_id=tx_id,
                )
                self._mark_dirty_if_published(playlist_id, now, tx_id)
