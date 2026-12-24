"""AI reputation recount: a weak Deezer-only flag counts again

Migration 54 stopped counting an ai_deezer flag under 0.6. The owner listened to a sample of
those tracks (2026-12-24): all AI. The rule is rolled back, so every label and artist is
recounted the old way. No track needs moving: none of them sat outside DISCARD in an open block
or in a category.

Revision ID: 20261224_55
Revises: 20261220_54
Create Date: 2026-12-24 12:00:00
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

revision = "20261224_55"
down_revision = "20261220_54"
branch_labels = None
depends_on = None

# ponytail: reuse migration 54's recount instead of copying its SQL.
_spec = importlib.util.spec_from_file_location(
    "m54", Path(__file__).with_name("20261220_54_weak_deezer_reputation.py")
)
_m54 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m54)


def upgrade() -> None:
    _m54._recount(0.0)


def downgrade() -> None:
    _m54._recount(0.6)
