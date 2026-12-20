"""Delta planner for Spotify republish: apply_ops(current, plan) == desired."""

from __future__ import annotations

import random

from collector.curation.spotify_playlist_sync import (
    InsertOp,
    MoveOp,
    RemoveOp,
    apply_ops,
    plan_spotify_sync,
)

A, B, C, D = (f"spotify:track:{x}" for x in "abcd")


def _check(current, desired):
    ops = plan_spotify_sync(current, desired)
    assert apply_ops(current, ops) == desired
    return ops


def test_plan_noop() -> None:
    assert _check([A, B, C], [A, B, C]) == []


def test_plan_prepend() -> None:
    assert _check([C, D], [A, B, C, D]) == [InsertOp(0, [A, B])]


def test_plan_remove_middle() -> None:
    assert _check([A, B, C], [A, C]) == [RemoveOp([B])]


def test_plan_reorder_one() -> None:
    assert _check([A, B, C, D], [D, A, B, C]) == [MoveOp(3, 0)]


def test_plan_duplicate_uri_removed_and_reinserted_once() -> None:
    _check([A, B, A], [A, B])


def test_plan_duplicate_in_desired() -> None:
    _check([A, B], [A, B, A])


def test_plan_unknown_items_left_in_place() -> None:
    local = "spotify:local:x"
    current = [local, A, None, B]
    ops = plan_spotify_sync(current, [B, A])
    assert RemoveOp([local]) in ops
    result = apply_ops(current, ops)
    assert None in result
    assert [u for u in result if u is not None] == [B, A]


def test_plan_batches_of_100() -> None:
    new = [f"spotify:track:n{i}" for i in range(250)]
    ops = _check([A], [*new, A])
    assert [(o.position, len(o.uris)) for o in ops] == [(0, 100), (100, 100), (200, 50)]

    old = [f"spotify:track:o{i}" for i in range(150)]
    ops = _check([*old, A], [A])
    assert [len(o.uris) for o in ops if isinstance(o, RemoveOp)] == [100, 50]


def test_apply_move_forward_follows_spotify_rule() -> None:
    # range_start < insert_before: item lands before the item at insert_before.
    assert apply_ops([A, B, C, D], [MoveOp(0, 3)]) == [B, C, A, D]


def test_plan_random_shuffles() -> None:
    rng = random.Random(7)
    pool = [f"spotify:track:r{i}" for i in range(30)]
    for _ in range(300):
        current = rng.sample(pool, rng.randint(0, 20))
        current += rng.sample(current, min(len(current), rng.randint(0, 2)))
        rng.shuffle(current)
        _check(current, rng.sample(pool, rng.randint(0, 20)))
