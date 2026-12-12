"""clouder_tracks.analysis_pending: the claim reads only tracks still waiting for analysis

The claim walked every matched track newest release first and skipped the analysed ones.
Analysis goes the same way, so the head of that order is exactly the ~280k analysed tracks:
each claim probed all of them before its first hit (Aurora I/O 40-127M reads a day,
2026-12-07..11; migrations 50/51 made the probes index-only, still one per analysed track).

The flag lives on the row the walk orders by, and a partial index holds only the flagged
rows: the first `limit` entries of ix_clouder_tracks_analysis_pending are the claim, whatever
the catalog size. Triggers keep the flag in step with every writer of track_analyses and
vendor_track_map (claim, results, requeue, vendor match, profile upload, admin SQL).

A track is pending when it has a ytmusic match and one of analysis_pending_analyzers() has
no final row (ok / failed / unusable_source); a lease, live or expired, is not final. The
claim still checks its own analyzers and live leases per row: the flag only narrows the walk.

To track another analyzer: CREATE OR REPLACE analysis_pending_analyzers() and run the
recount (_RECOUNT below) in a new migration, and update PENDING_ANALYZERS in
collector/schemas.py (tests/db/test_analysis_pending_pg.py checks they match).

Revision ID: 20261212_52
Revises: 20261211_51
Create Date: 2026-12-12 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261212_52"
down_revision = "20261211_51"
branch_labels = None
depends_on = None

_FUNCTIONS = [
    """
    CREATE FUNCTION analysis_pending_analyzers() RETURNS text[]
    LANGUAGE sql IMMUTABLE AS $$ SELECT ARRAY['ai_deezer', 'ai_lofcz', 'light_profile'] $$
    """,
    """
    CREATE FUNCTION analysis_pending_of(p_track_id text) RETURNS boolean
    LANGUAGE sql STABLE AS $$
        SELECT EXISTS (
                   SELECT 1 FROM vendor_track_map v
                   WHERE v.clouder_track_id = p_track_id AND v.vendor = 'ytmusic')
               AND EXISTS (
                   SELECT 1 FROM unnest(analysis_pending_analyzers()) AS w(analyzer)
                   WHERE NOT EXISTS (
                       SELECT 1 FROM track_analyses a
                       WHERE a.track_id = p_track_id AND a.analyzer = w.analyzer
                         AND a.status <> 'leased'))
    $$
    """,
    """
    CREATE FUNCTION set_analysis_pending(p_track_id text) RETURNS void
    LANGUAGE sql AS $$
        UPDATE clouder_tracks SET analysis_pending = analysis_pending_of(id)
        WHERE id = p_track_id AND analysis_pending IS DISTINCT FROM analysis_pending_of(id)
    $$
    """,
    # A lease never finishes a track: skip lease-only writes (every claim inserts or takes
    # over `limit` x analyzers of them).
    """
    CREATE FUNCTION track_analyses_set_pending() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            PERFORM set_analysis_pending(OLD.track_id);
        ELSIF TG_OP = 'INSERT' THEN
            IF NEW.status <> 'leased' THEN
                PERFORM set_analysis_pending(NEW.track_id);
            END IF;
        ELSE
            IF OLD.track_id <> NEW.track_id OR OLD.analyzer <> NEW.analyzer THEN
                PERFORM set_analysis_pending(OLD.track_id);
            END IF;
            IF NOT (OLD.status = 'leased' AND NEW.status = 'leased') THEN
                PERFORM set_analysis_pending(NEW.track_id);
            END IF;
        END IF;
        RETURN NULL;
    END $$
    """,
    """
    CREATE FUNCTION vendor_track_map_set_pending() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN
            PERFORM set_analysis_pending(OLD.clouder_track_id);
        END IF;
        IF TG_OP <> 'DELETE' THEN
            PERFORM set_analysis_pending(NEW.clouder_track_id);
        END IF;
        RETURN NULL;
    END $$
    """,
]

_TRIGGERS = [
    """
    CREATE TRIGGER trg_track_analyses_set_pending
    AFTER INSERT OR UPDATE OR DELETE ON track_analyses
    FOR EACH ROW EXECUTE FUNCTION track_analyses_set_pending()
    """,
    # An upsert that only moves the match to another video keeps the track matched.
    """
    CREATE TRIGGER trg_vendor_track_map_set_pending
    AFTER INSERT OR DELETE OR UPDATE OF clouder_track_id, vendor ON vendor_track_map
    FOR EACH ROW EXECUTE FUNCTION vendor_track_map_set_pending()
    """,
]

_RECOUNT = """
    UPDATE clouder_tracks SET analysis_pending = analysis_pending_of(id)
    WHERE analysis_pending IS DISTINCT FROM analysis_pending_of(id)
"""


def upgrade() -> None:
    op.add_column(
        "clouder_tracks",
        sa.Column("analysis_pending", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    for sql in _FUNCTIONS + _TRIGGERS:
        op.execute(sql)
    op.execute(_RECOUNT)
    op.create_index(
        "ix_clouder_tracks_analysis_pending",
        "clouder_tracks",
        [sa.text("publish_date DESC NULLS LAST"), sa.text("created_at DESC"), "id"],
        postgresql_include=["length_ms"],
        postgresql_where=sa.text("analysis_pending"),
    )


def downgrade() -> None:
    op.drop_index("ix_clouder_tracks_analysis_pending", table_name="clouder_tracks")
    op.execute("DROP TRIGGER trg_vendor_track_map_set_pending ON vendor_track_map")
    op.execute("DROP TRIGGER trg_track_analyses_set_pending ON track_analyses")
    for name in (
        "vendor_track_map_set_pending()",
        "track_analyses_set_pending()",
        "set_analysis_pending(text)",
        "analysis_pending_of(text)",
        "analysis_pending_analyzers()",
    ):
        op.execute(f"DROP FUNCTION {name}")
    op.drop_column("clouder_tracks", "analysis_pending")
