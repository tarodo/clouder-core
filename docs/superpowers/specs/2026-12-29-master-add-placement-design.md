# Add to a master: top or bottom — design and plan

Date: 2026-12-29. Status: approved. Builds on `2026-12-20-master-playlists-design.md`.

## Intent

The owner wants to choose where tracks land when adding them to a master
playlist. Today the place is fixed by the path: a merge goes to the top,
"Add tracks" goes to the end.

## Design

- **API:** optional `placement: "top" | "bottom"` on
  `POST /playlists/{id}/merge` (default `top`) and
  `POST /playlists/{id}/tracks` (default `bottom`). Without the field nothing
  changes. No migration, no new routes.
- **UI:** a Top / Bottom switch in the merge confirm dialog (default Top) and
  in the Add tracks modal (default Bottom, shown only for a master).
- Added tracks keep their order. Duplicates are skipped and stay in place.
- Publishing is unchanged: both syncs already insert at a position.

Non-goals: Spotify import and the player's one-tap playlist buttons keep
adding to the end (no extra click there).

## Approaches

1. **Choice per add** — chosen by owner.
2. A "where to add" setting on the master: needs a migration, no per-add choice.
3. Append, then `tracks/move`: one request per track, half-applied on failure.

## Plan

1. Backend: `_insert_tracks(...)` in `playlists_ordering.py` (one place that
   shifts or finds the end), used by `merge_into_master` and `append_tracks`;
   schema fields; handlers. Tests on real PostgreSQL plus handler tests
   (default, explicit value, bad value → 422).
2. OpenAPI: both routes, regenerate `openapi.yaml` and `schema.d.ts`.
3. Frontend: `PlacementControl`, both hooks and dialogs, tests.
4. `docs/frontend/features.md`.
