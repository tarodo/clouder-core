"""track_analyses: the primary key carries the lease columns

Migration 50's covering twin (ix_track_analyses_claim) never served the claim's per-track
probe on prod: for a one-row probe the planner rounds the heap fetches of a partly
all-visible table (73% on prod) up to one page, so the twin costs the same as the plain
primary key and loses the tie. With the columns in the key itself there is one index on
(track_id, analyzer) and the probe is index-only. ON CONFLICT (track_id, analyzer) infers the
new key as before.

Revision ID: 20261211_51
Revises: 20261211_50
Create Date: 2026-12-11 19:00:00
"""

from __future__ import annotations

from alembic import op

revision = "20261211_51"
down_revision = "20261211_50"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX pk_track_analyses_covering ON track_analyses"
        " (track_id, analyzer) INCLUDE (status, leased_until, lease_id)"
    )
    op.execute(
        "ALTER TABLE track_analyses DROP CONSTRAINT pk_track_analyses,"
        " ADD CONSTRAINT pk_track_analyses PRIMARY KEY USING INDEX pk_track_analyses_covering"
    )
    op.execute("DROP INDEX ix_track_analyses_claim")


def downgrade() -> None:
    op.execute(
        "CREATE INDEX ix_track_analyses_claim ON track_analyses"
        " (track_id, analyzer) INCLUDE (status, leased_until, lease_id)"
    )
    op.execute("CREATE UNIQUE INDEX pk_track_analyses_plain ON track_analyses (track_id, analyzer)")
    op.execute(
        "ALTER TABLE track_analyses DROP CONSTRAINT pk_track_analyses,"
        " ADD CONSTRAINT pk_track_analyses PRIMARY KEY USING INDEX pk_track_analyses_plain"
    )
