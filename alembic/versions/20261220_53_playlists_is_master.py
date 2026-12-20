"""playlists.is_master: a playlist flagged as a master (cap 5000 tracks)

Revision ID: 20261220_53
Revises: 20261212_52
Create Date: 2026-12-20 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261220_53"
down_revision = "20261212_52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "playlists",
        sa.Column("is_master", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )


def downgrade() -> None:
    op.drop_column("playlists", "is_master")
