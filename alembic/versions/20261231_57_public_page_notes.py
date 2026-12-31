"""public_page_similar + public_page_lines: notes about the public page's tracks (ADR-0033)

Revision ID: 20261231_57
Revises: 20261230_56
Create Date: 2026-12-31 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261231_57"
down_revision = "20261230_56"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_page_similar",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column(
            "track_id",
            sa.String(36),
            sa.ForeignKey("clouder_tracks.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("similar_ids", postgresql.JSONB(), nullable=False),
        sa.Column("compared", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "public_page_lines",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("entity_id", sa.String(36), primary_key=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("ru", sa.Text(), nullable=True),
        sa.Column("edited", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('artist', 'label')", name="ck_public_page_lines_kind"),
    )


def downgrade() -> None:
    op.drop_table("public_page_lines")
    op.drop_table("public_page_similar")
