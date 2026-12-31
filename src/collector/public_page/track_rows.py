"""How a track is read for the public page: the same columns for an episode's and a similar one."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .model import Track, track_title

# For `clouder_tracks t` joined with VIDEO_JOIN.
TRACK_COLUMNS = """t.title, t.mix_name, t.spotify_id, t.length_ms,
       v.vendor_track_id AS video_id,
       (SELECT string_agg(a.name, ', ' ORDER BY ta.role, a.name)
        FROM clouder_track_artists ta JOIN clouder_artists a ON a.id = ta.artist_id
        WHERE ta.track_id = t.id) AS artists"""
VIDEO_JOIN = "LEFT JOIN vendor_track_map v ON v.clouder_track_id = t.id AND v.vendor = 'ytmusic'"


def track_from(row: Mapping[str, Any]) -> Track:
    return Track(
        title=track_title(row["title"], row["mix_name"]),
        artists=row["artists"] or "",
        spotify_id=row["spotify_id"],
        video_id=row["video_id"],
        length_ms=None if row["length_ms"] is None else int(row["length_ms"]),
    )
