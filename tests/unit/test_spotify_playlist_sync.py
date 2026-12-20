"""Delta planner for Spotify republish: apply_ops(current, plan) == desired."""

from __future__ import annotations

import random

from collector.curation.spotify_playlist_sync import (
    InsertOp,
    MoveOp,
    RemoveOp,
    apply_ops,
    plan_min_moves,
    plan_spotify_sync,
)

A, B, C, D = (f"spotify:track:{x}" for x in "abcd")


LOCAL = "spotify:local:x"


def _check(current, desired):
    ops = plan_spotify_sync(current, desired)
    result = apply_ops(current, ops)
    assert [u for u in result if u is not None and u != LOCAL] == desired
    return ops


def _lis_len(seq):
    best = [1] * len(seq)
    for i in range(len(seq)):
        for j in range(i):
            if seq[j] < seq[i]:
                best[i] = max(best[i], best[j] + 1)
    return max(best, default=0)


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
    current = [LOCAL, A, None, B]
    ops = _check(current, [B, A])
    result = apply_ops(current, ops)
    assert LOCAL in result and None in result
    assert not any(isinstance(o, RemoveOp) for o in ops)


def test_plan_move_one_down() -> None:
    assert len(_check([A, B, C, D], [B, C, D, A])) == 1


def test_plan_move_top_to_bottom_5000_is_one_move() -> None:
    uris = [f"spotify:track:t{i}" for i in range(5000)]
    assert _check(uris, [*uris[1:], uris[0]]) == [MoveOp(0, 5000)]


def test_min_moves_never_moves_free_items() -> None:
    work = [None, C, None, B, A]
    moves = plan_min_moves(work, [A, B, C])
    assert len(moves) == 2
    result = apply_ops(work, [MoveOp(s, b) for s, b in moves])
    assert [u for u in result if u is not None] == [A, B, C]
    assert result.index(None) == 0  # leading null track never moved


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
    for _ in range(500):
        current = rng.sample(pool, rng.randint(0, 20))
        current += rng.sample(current, min(len(current), rng.randint(0, 2)))
        current += [None] * rng.randint(0, 3) + [LOCAL] * rng.randint(0, 1)
        rng.shuffle(current)
        desired = rng.sample(pool, rng.randint(0, 20))
        ops = _check(current, desired)

        counts = {u: current.count(u) for u in current}
        work = [u for u in current if u in desired and counts[u] == 1]
        rank = {u: r for r, u in enumerate(u for u in desired if u in work)}
        moves = [o for o in ops if isinstance(o, MoveOp)]
        assert len(moves) == len(rank) - _lis_len([rank[u] for u in work])
