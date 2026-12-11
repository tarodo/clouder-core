"""Analysis claim: covering indexes for the catalog walk

The claim walks matched tracks newest release first and skips every one already analysed,
probing vendor_track_map and track_analyses per track. Those probes read the tables' heaps
(fat payload / result jsonb), ~110k pages per claim cold; once the analysed part passed ~280k
tracks a claim outran the gateway's 30 s and the analyzer's retries kept Aurora reading
(2026-12-07..11). With these indexes every probe is index-only (~18k pages cold, ~0 warm) and
the walk follows the release order instead of sorting the catalog.

ponytail: still O(analysed tracks) in CPU; a pending-analysis queue table makes it O(limit)
if the catalog outgrows this.

Revision ID: 20261211_50
Revises: 20261101_49
Create Date: 2026-12-11 18:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261211_50"
down_revision = "20261101_49"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_clouder_tracks_by_release",
        "clouder_tracks",
        [sa.text("publish_date DESC NULLS LAST"), sa.text("created_at DESC"), "id"],
        postgresql_include=["length_ms"],
    )
    op.create_index(
        "ix_vendor_track_map_ytmusic",
        "vendor_track_map",
        ["clouder_track_id"],
        postgresql_include=["vendor_track_id"],
        postgresql_where=sa.text("vendor = 'ytmusic'"),
    )
    op.create_index(
        "ix_track_analyses_claim",
        "track_analyses",
        ["track_id", "analyzer"],
        postgresql_include=["status", "leased_until", "lease_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_track_analyses_claim", table_name="track_analyses")
    op.drop_index("ix_vendor_track_map_ytmusic", table_name="vendor_track_map")
    op.drop_index("ix_clouder_tracks_by_release", table_name="clouder_tracks")
