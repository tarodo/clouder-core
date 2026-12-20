"""Delta plan for republishing a Spotify playlist.

Replacing every item resets each track's "date added" on Spotify. Instead we
remove what is gone, move what is out of order and insert what is new at its
position, so untouched items keep their date. Ops apply in list order.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass

_BATCH = 100  # Spotify caps add/remove bodies at 100 URIs


@dataclass(frozen=True)
class RemoveOp:
    uris: list[str]  # every occurrence of each URI is removed


@dataclass(frozen=True)
class MoveOp:
    range_start: int
    insert_before: int  # range_length is always 1


@dataclass(frozen=True)
class InsertOp:
    position: int
    uris: list[str]


Op = RemoveOp | MoveOp | InsertOp


def _is_free(uri: str | None) -> bool:
    # Null tracks can't be addressed; DELETE on local files is unverified.
    return uri is None or uri.startswith("spotify:local:")


def _move(items: list, range_start: int, insert_before: int) -> None:
    """Spotify reorder, range_length 1: the item at range_start lands before
    the item currently at insert_before."""
    item = items.pop(range_start)
    items.insert(insert_before - 1 if insert_before > range_start else insert_before, item)


def plan_min_moves(work: list, target_order: list) -> list[tuple[int, int]]:
    """Fewest single-item moves that put the `target_order` items of `work`
    in that order; other items (None, local files) stay anywhere, unmoved.
    Each `target_order` item must occur in `work` exactly once. Returns
    (range_start, insert_before) pairs to apply in order; mutates nothing."""
    rank = {u: r for r, u in enumerate(target_order)}
    seq = [rank[u] for u in work if u in rank]
    # Longest increasing subsequence of ranks stays put (patience, O(n log n)).
    tails: list[int] = []  # tails[n] = seq index ending the best run of length n+1
    tail_ranks: list[int] = []
    prev = [-1] * len(seq)
    for i, r in enumerate(seq):
        n = bisect_left(tail_ranks, r)
        prev[i] = tails[n - 1] if n else -1
        if n == len(tails):
            tails.append(i)
            tail_ranks.append(r)
        else:
            tails[n] = i
            tail_ranks[n] = r
    fixed: set[int] = set()
    i = tails[-1] if tails else -1
    while i >= 0:
        fixed.add(seq[i])
        i = prev[i]

    work = list(work)
    moves: list[tuple[int, int]] = []
    for r, u in enumerate(target_order):
        if r in fixed:
            continue
        # Lower ranks are already in order, so slot u right after its predecessor.
        before = work.index(target_order[r - 1]) + 1 if r else 0
        start = work.index(u)
        moves.append((start, before))
        _move(work, start, before)
    return moves


def plan_spotify_sync(current: list[str | None], desired: list[str]) -> list[Op]:
    """Untouched items keep their position (and "date added"). Null tracks and
    local files are never removed or moved."""
    counts = Counter(u for u in current if u is not None and not _is_free(u))
    wanted = set(desired)
    remove = [u for u in counts if u not in wanted or counts[u] > 1]
    ops: list[Op] = [RemoveOp(remove[i : i + _BATCH]) for i in range(0, len(remove), _BATCH)]
    gone = set(remove)
    work = [u for u in current if u not in gone]

    # Keep the first desired occurrence of each URI already on Spotify; the
    # rest (new URIs, repeats inside desired) get inserted.
    kept = {u for u in work if not _is_free(u)}
    seen: set[str] = set()
    insert = []
    for u in desired:
        insert.append(u not in kept or u in seen)
        seen.add(u)

    present = [u for u, ins in zip(desired, insert) if not ins]
    for start, before in plan_min_moves(work, present):
        ops.append(MoveOp(start, before))
        _move(work, start, before)

    pos = 0  # work index just past the last placed desired item
    k = 0
    while k < len(desired):
        if not insert[k]:
            pos = work.index(desired[k], pos) + 1
            k += 1
            continue
        end = k
        while end < len(desired) and insert[end]:
            end += 1
        for s in range(k, end, _BATCH):
            chunk = desired[s : min(s + _BATCH, end)]
            ops.append(InsertOp(pos, chunk))
            work[pos:pos] = chunk
            pos += len(chunk)
        k = end
    return ops


def apply_ops(current: list[str | None], ops: list[Op]) -> list[str | None]:
    """Simulate `ops` with Spotify semantics."""
    out = list(current)
    for op in ops:
        if isinstance(op, RemoveOp):
            drop = set(op.uris)
            out = [u for u in out if u is None or u not in drop]
        elif isinstance(op, MoveOp):
            _move(out, op.range_start, op.insert_before)
        else:
            out[op.position : op.position] = op.uris
    return out
