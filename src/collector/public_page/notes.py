"""Notes about the page's tracks: what the artists and the label are, and what sounds similar.

Everything here is prepared ahead by `notes_job` and only read when the page is built.
Similar tracks are counted once per track and kept, so the page doesn't change by itself.
Descriptions come from the enrichment (`tagline`, English); their Russian text is the
translator's until the owner corrects it.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from collector.data_api import DataAPIClient
from collector.repositories.analysis import AI_FLAGGED_SQL
from collector.repositories.similarity import VERSION
from collector.similar_tracks import SimilarTracksRepository

from .model import Line, Notes, Text, Track
from .track_rows import TRACK_COLUMNS, VIDEO_JOIN, track_from

LineKey = tuple[str, str]  # kind ('artist' or 'label') and the id of that artist or label

# Every track of the page's episodes once, with the newest episode it is in.
_SHOWN = """shown AS (
    SELECT DISTINCT ON (pt.track_id) pt.track_id, e.number, pt.position
    FROM playlist_episodes e
    JOIN playlists p ON p.id = e.playlist_id AND p.deleted_at IS NULL
    JOIN playlist_tracks pt ON pt.playlist_id = e.playlist_id
    WHERE e.user_id = :user_id
    ORDER BY pt.track_id, e.number DESC
)"""

_LINES_SQL = f"""
WITH {_SHOWN}, described AS (
    SELECT s.track_id, s.number, s.position, 0 AS part, ta.role,
           'artist' AS kind, a.id, a.name, i.tagline
    FROM shown s
    JOIN clouder_track_artists ta ON ta.track_id = s.track_id
    JOIN clouder_artists a ON a.id = ta.artist_id
    JOIN clouder_artist_info i ON i.artist_id = a.id
    UNION ALL
    SELECT s.track_id, s.number, s.position, 1, '', 'label', l.id, l.name, i.tagline
    FROM shown s
    JOIN clouder_tracks t ON t.id = s.track_id
    JOIN clouder_albums al ON al.id = t.album_id
    JOIN clouder_labels l ON l.id = al.label_id
    JOIN clouder_label_info i ON i.label_id = l.id
)
SELECT d.track_id, d.kind, d.id, d.name, btrim(d.tagline) AS en,
       pl.source, pl.ru, coalesce(pl.edited, FALSE) AS edited, coalesce(pl.hidden, FALSE) AS hidden
FROM described d
LEFT JOIN public_page_lines pl
  ON pl.user_id = :user_id AND pl.kind = d.kind AND pl.entity_id = d.id
WHERE btrim(d.tagline) <> ''
ORDER BY d.number DESC, d.position, d.track_id, d.part, d.role, d.name, d.id
"""

_SIMILAR_SQL = f"""
WITH {_SHOWN}
SELECT s.track_id, t.style_id, ps.similar_ids, ps.compared,
       t.style_id IS NOT NULL AND EXISTS (
           SELECT 1 FROM vendor_track_map v
           JOIN audio_embeddings e ON e.video_id = v.vendor_track_id AND e.version = :version
           WHERE v.clouder_track_id = t.id AND v.vendor = 'ytmusic') AS analyzed
FROM shown s
JOIN clouder_tracks t ON t.id = s.track_id
LEFT JOIN public_page_similar ps ON ps.user_id = :user_id AND ps.track_id = s.track_id
"""

_TRACKS_SQL = f"""
SELECT t.id, {TRACK_COLUMNS}, {AI_FLAGGED_SQL} AS flagged
FROM clouder_tracks t {VIDEO_JOIN}
WHERE t.id = ANY(string_to_array(:ids, ','))
"""


@dataclass(frozen=True)
class LineRow:
    kind: str
    id: str
    name: str
    en: str
    ru: str | None  # None: not translated yet, or translated from an older text
    edited: bool
    hidden: bool


@dataclass(frozen=True)
class _Similar:
    style_id: str
    tracks: tuple[Track, ...]
    compared: int
    counted: bool  # False: never counted, or one of them is gone or flagged as AI since


def _line(row: Mapping[str, Any]) -> LineRow:
    current = row["edited"] or row["source"] == row["en"]
    return LineRow(
        kind=row["kind"],
        id=row["id"],
        name=row["name"],
        en=row["en"],
        ru=(row["ru"] or None) if current else None,
        edited=bool(row["edited"]),
        hidden=bool(row["hidden"]),
    )


class NotesStore:
    def __init__(self, data_api: DataAPIClient) -> None:
        self._data_api = data_api

    def load(self, user_id: str) -> tuple[dict[str, Notes], int]:
        """Notes by track id, and how many tracks still wait for a part of theirs."""
        lines: dict[str, list[Line]] = defaultdict(list)
        waiting: set[str] = set()
        for track_id, row in self._lines(user_id):
            if row.hidden:
                continue
            lines[track_id].append(Line(row.name, Text(ru=row.ru or row.en, en=row.en)))
            if row.ru is None:
                waiting.add(track_id)
        similar = self._similar(user_id)
        waiting |= {track_id for track_id, s in similar.items() if not s.counted}
        notes = {}
        for track_id in lines.keys() | similar.keys():
            found = similar.get(track_id)
            tracks = found.tracks if found else ()
            if lines[track_id] or tracks:
                notes[track_id] = Notes(
                    lines=tuple(lines[track_id]),
                    similar=tracks,
                    compared=found.compared if found else 0,
                )
        return notes, len(waiting)

    def count_similar(self, user_id: str, now: datetime) -> int:
        """Finds similar tracks for those that have none yet; returns how many it did."""
        by_style: dict[str, list[str]] = defaultdict(list)
        for track_id, s in self._similar(user_id).items():
            if not s.counted:
                by_style[s.style_id].append(track_id)
        finder = SimilarTracksRepository(self._data_api)
        for style_id, track_ids in by_style.items():
            near, compared = finder.nearest(track_ids=track_ids, style_id=style_id, user_id=user_id)
            for track_id in track_ids:
                self._data_api.execute(
                    """
                    INSERT INTO public_page_similar
                        (user_id, track_id, similar_ids, compared, created_at)
                    VALUES (:user_id, :track_id, :ids, :compared, :now)
                    ON CONFLICT (user_id, track_id) DO UPDATE
                    SET similar_ids = EXCLUDED.similar_ids, compared = EXCLUDED.compared,
                        created_at = EXCLUDED.created_at
                    """,
                    {
                        "user_id": user_id,
                        "track_id": track_id,
                        "ids": near.get(track_id, []),
                        "compared": compared,
                        "now": now,
                    },
                )
        return sum(len(ids) for ids in by_style.values())

    def list_lines(self, user_id: str) -> list[LineRow]:
        """Every description the page can show, the newest episode's first."""
        return list({(r.kind, r.id): r for _, r in self._lines(user_id)}.values())

    def untranslated(self, user_id: str) -> list[LineRow]:
        return [r for r in self.list_lines(user_id) if r.ru is None and not r.hidden]

    def save_translations(
        self, user_id: str, texts: Mapping[LineKey, tuple[str, str]], now: datetime
    ) -> None:
        """*texts*: the English source and its Russian text. The owner's own words stay."""
        for (kind, entity_id), (source, ru) in texts.items():
            self._data_api.execute(
                """
                INSERT INTO public_page_lines (user_id, kind, entity_id, source, ru, updated_at)
                VALUES (:user_id, :kind, :id, :source, :ru, :now)
                ON CONFLICT (user_id, kind, entity_id) DO UPDATE
                SET source = EXCLUDED.source, ru = EXCLUDED.ru, updated_at = EXCLUDED.updated_at
                WHERE NOT public_page_lines.edited
                """,
                {
                    "user_id": user_id,
                    "kind": kind,
                    "id": entity_id,
                    "source": source,
                    "ru": ru,
                    "now": now,
                },
            )

    def save_line(
        self,
        user_id: str,
        kind: str,
        entity_id: str,
        ru: str | None,
        hidden: bool,
        now: datetime,
    ) -> LineRow | None:
        """The owner's say on one line. No *ru* gives it back to the translator.
        None when the page has no such line."""
        old = self._line_of(user_id, kind, entity_id)
        if old is None:
            return None
        ru = ru or None
        edited = ru is not None and (old.edited or ru != old.ru)
        self._data_api.execute(
            """
            INSERT INTO public_page_lines
                (user_id, kind, entity_id, source, ru, edited, hidden, updated_at)
            VALUES (:user_id, :kind, :id, :source, :ru, :edited, :hidden, :now)
            ON CONFLICT (user_id, kind, entity_id) DO UPDATE
            SET source = EXCLUDED.source, ru = EXCLUDED.ru, edited = EXCLUDED.edited,
                hidden = EXCLUDED.hidden, updated_at = EXCLUDED.updated_at
            """,
            {
                "user_id": user_id,
                "kind": kind,
                "id": entity_id,
                "source": old.en,
                "ru": ru,
                "edited": edited,
                "hidden": hidden,
                "now": now,
            },
        )
        return LineRow(kind, entity_id, old.name, old.en, ru, edited, hidden)

    def hide_line(
        self, user_id: str, kind: str, entity_id: str, hidden: bool, now: datetime
    ) -> LineRow | None:
        """Only the switch: the text and whose it is stay, even if changed a moment ago."""
        old = self._line_of(user_id, kind, entity_id)
        if old is None:
            return None
        self._data_api.execute(
            """
            INSERT INTO public_page_lines (user_id, kind, entity_id, source, hidden, updated_at)
            VALUES (:user_id, :kind, :id, :source, :hidden, :now)
            ON CONFLICT (user_id, kind, entity_id) DO UPDATE
            SET hidden = EXCLUDED.hidden, updated_at = EXCLUDED.updated_at
            """,
            {
                "user_id": user_id,
                "kind": kind,
                "id": entity_id,
                "source": old.en,
                "hidden": hidden,
                "now": now,
            },
        )
        return replace(old, hidden=hidden)

    def _line_of(self, user_id: str, kind: str, entity_id: str) -> LineRow | None:
        return next(
            (r for r in self.list_lines(user_id) if (r.kind, r.id) == (kind, entity_id)), None
        )

    def _lines(self, user_id: str) -> list[tuple[str, LineRow]]:
        rows = self._data_api.execute(_LINES_SQL, {"user_id": user_id})
        return [(r["track_id"], _line(r)) for r in rows]

    def _similar(self, user_id: str) -> dict[str, _Similar]:
        """By track id; tracks that can't be compared (not analyzed) and never were are absent."""
        rows = self._data_api.execute(_SIMILAR_SQL, {"user_id": user_id, "version": VERSION})
        kept: dict[str, list[str] | None] = {}
        for r in rows:
            ids = r["similar_ids"]
            kept[r["track_id"]] = json.loads(ids) if isinstance(ids, str) else ids
        wanted = sorted({i for ids in kept.values() for i in ids or ()})
        good: dict[str, Track] = {}
        if wanted:
            for t in self._data_api.execute(_TRACKS_SQL, {"ids": ",".join(wanted)}):
                if not t["flagged"]:
                    good[t["id"]] = track_from(t)
        result = {}
        for r in rows:
            ids = kept[r["track_id"]]
            if ids is None and not r["analyzed"]:
                continue
            tracks = [good[i] for i in ids or () if i in good]
            result[r["track_id"]] = _Similar(
                style_id=r["style_id"],
                tracks=tuple(t for t in tracks if t.video_id),
                compared=int(r["compared"] or 0),
                # Not analyzed any more: nothing to recount with, so what is left stays.
                counted=not r["analyzed"] or (ids is not None and len(tracks) == len(ids)),
            )
        return result
