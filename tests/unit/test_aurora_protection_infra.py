"""The production database cannot be deleted by accident and keeps a week of backups."""

from __future__ import annotations

import re
from pathlib import Path

RDS = (Path(__file__).resolve().parents[2] / "infra" / "rds.tf").read_text()
CLUSTER = RDS[RDS.index('resource "aws_rds_cluster" "aurora"') :]
CLUSTER = CLUSTER[: CLUSTER.index("\n}\n")]


def test_aurora_cluster_is_protected() -> None:
    for pattern in (
        r"deletion_protection\s*=\s*true",
        r"skip_final_snapshot\s*=\s*false",
        r'final_snapshot_identifier\s*=\s*"\$\{local\.name_prefix\}-aurora-final"',
        r"backup_retention_period\s*=\s*7",
        r"copy_tags_to_snapshot\s*=\s*true",
    ):
        assert re.search(pattern, CLUSTER), pattern


def test_aws_minor_upgrades_do_not_break_deploys() -> None:
    # AWS upgraded 16.11 to 16.13 on 2026-11-16 (auto minor upgrade): a pinned version made every
    # later deploy plan a downgrade, which RDS rejects.
    assert re.search(r"ignore_changes\s*=\s*\[\s*engine_version\s*\]", CLUSTER)
