# Master playlists — design

Date: 2026-12-20. Status: approved 2026-12-20, implemented.

## Intent

The owner curates 3–4 recurring playlist themes. Today every week ships as a
new, fixed Spotify / YouTube Music playlist, so a listener has to find a new
link each week. Goal: one permanent playlist per theme (a **master**) that
listeners follow once. Each week the owner builds a regular playlist as a
draft, merges it into the master (new tracks land on top), and publishes the
master. The master stays a normal, fully editable playlist: reorder, remove,
cover, description.

Success: a listener who follows a master sees new tracks at the top every
week, with older tracks keeping their original "date added" in Spotify.

## Goals

- Mark a playlist as master (on create and via edit).
- "Merge into master" on a regular playlist: copies its tracks to the top of
  the chosen master, in the source's order; tracks already in the master are
  skipped and stay where they are.
- After merge the source playlist becomes `completed`; the UI offers to
  publish the master.
- Spotify publish syncs only the delta (insert / remove / reorder) instead of
  replacing every track, for **all** playlists (one code path).
- Masters grow without limit up to the platform ceiling; the owner trims the
  tail by hand, picking individual tracks (owner, 2026-12-20).
- Playlists larger than one page (200 tracks) stay editable: the track list
  loads in pages ("load more"), reorder moves one track at a time.

## Non-goals

- No auto-trim / rolling window (owner chose unbounded growth, 2026-12-20).
- No live link between source and master: merge is a one-shot copy. Editing
  the source later doesn't touch the master; merging again adds only tracks
  not yet in the master.
- No auto-publish on merge — the owner publishes after reviewing.
- Specials (one-off playlists) keep today's behaviour; nothing changes for
  them except the Spotify delta sync.

## Anti-goals

- Republishing a master must not reset "date added" for every track in
  Spotify (that's what full replace does today) — listeners would lose sight
  of what's new.
- A merge must never half-apply: shifting master positions, inserting tracks
  and completing the source happen in one DB transaction.
- Merging must not be able to target a non-master (e.g. a special) by
  mistake.

## Constraints (from the codebase)

- `playlist_tracks` PK is `(playlist_id, track_id)` — a track appears once
  per playlist. `(playlist_id, position)` is UNIQUE DEFERRABLE INITIALLY
  DEFERRED.
- `MAX_TRACKS_PER_PLAYLIST = 1000` (`curation/playlists_service.py`). At
  ~30–50 tracks/week a master hits it in ~6 months.
- Spotify publish (`curation/playlists_publish_service.py`) does
  `replace_tracks` + `append_tracks` — full replace, resets added_at.
  `list_tracks(limit=10_000)` there.
- YT publish (`curation/ytmusic_publish_service.py`) already diff-syncs:
  remove missing, append new at the end, then a selection-style reorder pass
  (`move_item`, 50 quota units each). YouTube Data API v3, default 10k
  units/day.
- Every mutation calls `_mark_dirty_if_published` → `needs_republish` /
  `ytmusic_needs_republish`. The UI already shows a drift badge from that.
- A new route needs three places: `_ROUTE_TABLE`, `scripts/generate_openapi.py`
  ROUTES (then regenerate `docs/api/openapi.yaml` and
  `frontend/src/api/schema.d.ts`), and `infra/curation_routes_playlists.tf`.
- `GET /playlists/{id}/tracks` caps `limit` at 200 (`curation/http.py`);
  `usePlaylistTracks` fetches one page (`limit=200, offset=0`), so tracks
  past 200 are invisible today. `POST /playlists/{id}/tracks/order` requires
  the **full** track set (`validate_reorder_set`) — unusable once the list
  is paged.
- Curation Lambda behind API Gateway: ~29 s request budget.
- Migration chain head is `20261212_52_analysis_pending.py` → new one is 53.
  Deploy is two-phase (migration before API Lambda).

## Approaches considered

1. **`is_master` flag on `playlists` + merge endpoint** — *chosen by owner.*
   Master is a regular playlist with a flag; it gets a badge and its own
   section; the merge dropdown lists only masters. Cost: one migration and
   the usual three-place route registration.
2. **No flag, merge into any active playlist.** No migration, but specials
   and current drafts show up in the merge target list, masters look like any
   other playlist. Rejected: weaker against "can't merge into a special by
   mistake", and the owner asked to *create* masters explicitly.
3. **Master auto-assembled from linked source playlists.** Rejected: breaks
   manual editing — a track removed from the master would come back on the
   next rebuild.

Spotify delta sync for all playlists (not just masters) was chosen over a
master-only path: one code path, and specials also keep added_at on
republish.

## Design

### Data

Migration 53: `playlists.is_master BOOLEAN NOT NULL DEFAULT FALSE`. Add to
`db_models.Playlist` and `PlaylistRow`.

Track cap: masters get `MAX_TRACKS_PER_MASTER = 5000` (YouTube Music's
playlist ceiling); regular playlists stay at 1000. *(Builder's call where the
check lives; `append_tracks` already enforces the regular cap.)*

A master's `status` stays `active`; it is never auto-completed.

### API

- `POST /playlists` and `PATCH /playlists/{id}` accept `is_master: bool`.
  Playlist responses include `is_master`. `GET /playlists` accepts
  `is_master=true|false` filter (for the merge dropdown).
- **New:** `POST /playlists/{id}/merge` body `{"master_playlist_id": "..."}`.
  - 404 if either playlist isn't the caller's / is deleted.
  - 422 if target isn't a master, if source **is** a master, or source ==
    target.
  - 422 (`PlaylistTrackLimitError`) if the master would exceed its cap.
  - Merging an empty source or one whose tracks are all already in the
    master is allowed: 0 added, source still completed.
  - Response: `{"added": n, "skipped_duplicates": m, "master": <playlist>}`.
- Repository `merge_into_master(user_id, source_id, master_id, now)`, one
  transaction:
  1. ownership + flag checks on both rows;
  2. read source track_ids in position order; drop ones already in master;
  3. cap check;
  4. `UPDATE playlist_tracks SET position = position + :n WHERE playlist_id = :master`
     (constraint is deferred, so the shift is safe);
  5. insert new tracks at positions `0..n-1`, `added_at = now`;
  6. `_mark_dirty_if_published(master)` when n > 0;
  7. source `status = 'completed'`, `updated_at = now`.
- **New:** `POST /playlists/{id}/tracks/move` body
  `{"track_id": "...", "position": n}` — moves one track to absolute index
  `n` (clamped to `0..count-1`), shifting the tracks in between by ±1, one
  transaction, marks dirty. 404 if the track isn't in the playlist. Works for
  every playlist; the full-set `tracks/order` endpoint stays for back-compat
  but the SPA stops using it.

### Big playlists in the SPA (owner chose: page + single-track moves)

Applies to all playlists (one code path), matters for masters:

- `usePlaylistTracks` becomes paged (`useInfiniteQuery`, 200 per page) with
  a "Load more" button under the list; the header shows the total count.
- Drag-reorder works within the loaded tracks; on drop the SPA calls
  `tracks/move` with the dragged track and its new absolute index, updating
  the cache optimistically. Keep the existing `DragOverlay` /
  `dropAnimation={null}` / `animateLayoutChanges` setup (CLAUDE.md gotcha 12).
- Remove stays per-track (existing endpoint). No bulk trim.
- No list virtualization: a few hundred rendered rows is fine; revisit if
  the owner routinely loads thousands.

### Spotify publish — delta sync

Replace the "replace all" step in `PlaylistsPublishService.publish` for an
already-published playlist with:

1. fetch the current Spotify items (`get_playlist_tracks` exists);
2. remove URIs not in the desired list (DELETE, ≤100 per call);
3. insert missing URIs **at their desired position** (POST with `position`,
   ≤100 per call, contiguous runs batched — for a merge that's one call at
   position 0);
4. reorder pass for anything still out of place (PUT with `range_start` /
   `insert_before` / `range_length`), mirroring YT's `_reorder_items`
   approach so the common case (prepend + untouched tail) makes zero moves.

First publish (no `spotify_playlist_id`) and orphan recreation keep the
current create + replace path. Duplicates of the same URI inside the Spotify
playlist (manual edits on Spotify's side) are removed by step 2's
remove-all-occurrences semantics and re-inserted once — acceptable.

New client methods: `add_tracks_at(id, uris, position)`, `remove_tracks(id,
uris)`, `move_range(id, range_start, insert_before, range_length)`. Use the
same path family the client already uses (`/playlists/{id}/tracks`); Spotify
also documents an `/items` variant — builder verifies which works for our app
before switching anything.

### YT Music publish

No behavioural change required — it already diff-syncs. Optimisation (my
call, optional in this scope): `add_items` passes `snippet.position` so
prepended tracks land in place and the reorder pass makes no moves, halving
quota for a merge (~40 tracks: ~2000 units instead of ~4000). Builder
verifies `position` on `playlistItems.insert` works for our playlists.

### Frontend (`frontend/src/features/playlists/`)

- `PlaylistFormDialog`: "Master playlist" switch (create + edit).
- `PlaylistsListPage` / `PlaylistsTable`: masters shown in their own section
  at the top with a "Master" badge and track count `n / 5000`.
- `PlaylistDetailPage`, any non-master playlist (active **or** completed, so
  a re-merge after edits is reachable): "Merge into master ▾" button next
  to Publish; dropdown of the user's masters. Hidden
  when the user has no masters. Confirm modal: "Add N tracks to the top of
  <master>? This playlist will be marked completed."
- After success: notification "Added 38, 2 were already there" with an
  action "Open master" → navigates to the master's page, where the existing
  drift badge + Publish buttons are the "update master" prompt.
- Master detail page: "Master" badge; no merge button.
- Telemetry: one `playlist_merged` event (added, skipped) following the
  existing publish telemetry pattern.

### Errors / edge cases

- Track removed from master in CLOUDER then the same track merged again
  later → it's re-added on top (not in master any more). Expected.
- Source already `completed` → merge still allowed (re-merge after edits).
- Master deleted while a draft points at it in the UI → 404, list refetch.
- Spotify delta sync fails midway → playlist stays dirty
  (`needs_republish` not cleared), next publish converges (all steps are
  idempotent against current Spotify state).

### Publish stays synchronous (my call)

Publish keeps running inside the API request. A weekly merge is cheap
(Spotify: one insert at position 0, no moves; YT: N inserts). Listing
items is the growing cost: ~50 Spotify pages / ~100 YT pages at 5000
tracks, which nears the ~29 s budget only at a size the owner reaches in
1–2 years. Mark the ceiling with a `ponytail:` comment in both publish
services; upgrade path = SQS worker + status polling. A big manual reorder
on Spotify is capped by the same budget — if it times out the playlist stays
dirty and the next Publish continues from Spotify's current state.

### Tests

- Repository: merge positions (prepend order, tail shifted, duplicates
  skipped), cap, flag checks, source completed, dirty flag set.
- Route: 404/422 matrix, response shape.
- `tracks/move`: up, down, to 0, to end, clamp, unknown track.
- Spotify publish: delta planner as a pure function (current URIs, desired
  URIs → remove / insert-at / moves), cases: prepend, removal from middle,
  reorder, duplicates on Spotify side, no-op.
- Frontend: merge button visibility, modal, success notification; master
  switch in form; "Load more" paging; drag → `tracks/move` with the right
  absolute index (browser test for the drag, per CLAUDE.md gotcha 11).

## Left to the builder

- Exact UI copy and layout of the masters section.
- Where the master cap check lives and the error message.
- Whether the YT `position` optimisation lands in this PR or a follow-up.
- Spotify `/tracks` vs `/items` path (verify against the live app).
