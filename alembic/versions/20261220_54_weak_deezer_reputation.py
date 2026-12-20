"""AI reputation recount: a weak Deezer-only flag no longer counts

Owner's call (2026-12-20): an ai_deezer flag scoring under 0.6 keeps the yellow "low" badge but
drives nothing, so it leaves the labels' and artists' ai_tracks. The collector counts this way
from now on; this migration recounts every label and artist once. Tracks already sent to DISCARD
stay there.

Revision ID: 20261220_54
Revises: 20261220_53
Create Date: 2026-12-20 18:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261220_54"
down_revision = "20261220_53"
branch_labels = None
depends_on = None


def _per_track(min_deezer: float) -> str:
    return f"""
    CROSS JOIN LATERAL (
        SELECT bool_or(ta.status = 'ok') AS checked,
               bool_or(ta.status = 'ok' AND (ta.result->>'ai_detected')::boolean
                       AND (ta.analyzer = 'ai_lofcz'
                            OR (ta.result->>'score')::float >= {min_deezer})) AS ai
        FROM track_analyses ta
        WHERE ta.track_id = t.id AND ta.analyzer IN ('ai_lofcz', 'ai_deezer')
    ) x"""


def _recount(min_deezer: float) -> None:
    per_track = _per_track(min_deezer)
    op.execute(f"""
UPDATE clouder_labels l
SET ai_total = c.total, ai_checked = c.checked, ai_tracks = c.ai
FROM (
    SELECT a.label_id, count(*) AS total, count(*) FILTER (WHERE x.checked) AS checked,
           count(*) FILTER (WHERE x.ai) AS ai
    FROM clouder_albums a
    JOIN clouder_tracks t ON t.album_id = a.id
    {per_track}
    WHERE a.label_id IS NOT NULL
    GROUP BY a.label_id
) c
WHERE l.id = c.label_id
  AND (l.ai_total, l.ai_checked, l.ai_tracks) IS DISTINCT FROM (c.total, c.checked, c.ai)
""")
    op.execute(f"""
UPDATE clouder_artists ar
SET ai_total = c.total, ai_checked = c.checked, ai_tracks = c.ai
FROM (
    SELECT p.artist_id, count(*) AS total, count(*) FILTER (WHERE x.checked) AS checked,
           count(*) FILTER (WHERE x.ai) AS ai
    FROM (SELECT DISTINCT artist_id, track_id FROM clouder_track_artists) p
    JOIN clouder_tracks t ON t.id = p.track_id
    {per_track}
    GROUP BY p.artist_id
) c
WHERE ar.id = c.artist_id
  AND (ar.ai_total, ar.ai_checked, ar.ai_tracks) IS DISTINCT FROM (c.total, c.checked, c.ai)
""")


def upgrade() -> None:
    _recount(0.6)


def downgrade() -> None:
    _recount(0.0)  # every Deezer flag counts again, as before
