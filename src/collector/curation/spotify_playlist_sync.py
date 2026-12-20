"""Delta plan for republishing a Spotify playlist.

Replacing every item resets each track's "date added" on Spotify. Instead we
remove what is gone, move what is out of order and insert what is new at its
position, so untouched items keep their date. Ops apply in list order.
"""

from __future__ import annotations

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


def plan_spotify_sync(current: list[str | None], desired: list[str]) -> list[Op]:
    """`None` in `current` is an item Spotify can't address (null track); it
    stays and drifts to the tail."""
    counts = Counter(u for u in current if u is not None)
    wanted = set(desired)
    remove = [u for u in counts if u not in wanted or counts[u] > 1]
    ops: list[Op] = [RemoveOp(remove[i : i + _BATCH]) for i in range(0, len(remove), _BATCH)]
    gone = set(remove)
    work = [u for u in current if u not in gone]

    # Keep the first desired occurrence of each URI already on Spotify; the
    # rest (new URIs, repeats inside desired) get inserted.
    kept = set(work)
    seen: set[str] = set()
    insert = []
    for u in desired:
        insert.append(u not in kept or u in seen)
        seen.add(u)

    # ponytail: selection pass, O(n²) list ops; fine at 5000 tracks.
    present = [u for u, ins in zip(desired, insert) if not ins]
    for i, target in enumerate(present):
        if work[i] == target:
            continue
        j = work.index(target, i)
        ops.append(MoveOp(j, i))
        work.insert(i, work.pop(j))

    k = 0
    while k < len(desired):
        if not insert[k]:
            k += 1
            continue
        end = k
        while end < len(desired) and insert[end]:
            end += 1
        for s in range(k, end, _BATCH):
            ops.append(InsertOp(s, desired[s : min(s + _BATCH, end)]))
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
            # Item at range_start goes before the item now at insert_before.
            item = out.pop(op.range_start)
            before = op.insert_before
            out.insert(before - 1 if before > op.range_start else before, item)
        else:
            out[op.position : op.position] = op.uris
    return out
