"""public_pages + playlist_episodes: the static public page (ADR-0033)

Revision ID: 20261230_56
Revises: 20261224_55
Create Date: 2026-12-30 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261230_56"
down_revision = "20261224_55"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_pages",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("singleton", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("settings", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("published_digest", sa.Text(), nullable=True),
        sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("singleton", name="uq_public_pages_singleton"),
        sa.CheckConstraint("singleton", name="ck_public_pages_singleton"),
    )
    op.create_table(
        "playlist_episodes",
        sa.Column(
            "playlist_id",
            sa.String(36),
            sa.ForeignKey("playlists.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("episode_date", sa.Date(), nullable=False),
        sa.Column("title_ru", sa.Text(), nullable=False),
        sa.Column("title_en", sa.Text(), nullable=False),
        sa.Column("picked_from", sa.Integer(), nullable=True),
        sa.Column("youtube_video_id", sa.String(11), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "number", name="uq_playlist_episodes_user_number"),
        sa.CheckConstraint("number > 0", name="ck_playlist_episodes_number"),
    )


def downgrade() -> None:
    op.drop_table("playlist_episodes")
    op.drop_table("public_pages")
