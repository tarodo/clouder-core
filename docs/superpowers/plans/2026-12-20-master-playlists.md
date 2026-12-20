# Master Playlists Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One permanent playlist per theme ("master"): weekly drafts merge into its top, the master stays fully editable at any size, and Spotify republish keeps each track's "date added".

**Architecture:** `playlists.is_master` flag; repository `merge_into_master` + `move_track` (one transaction each); two new curation routes; Spotify publish switches from full replace to a pure delta planner; SPA gets a master switch, masters section, merge button, paged track list and single-track moves.

**Tech Stack:** Python 3.12 Lambda (pydantic, psycopg via `DataAPIClient`), Alembic, Terraform API Gateway routes, React 19 + Mantine 9 + TanStack Query + dnd-kit, vitest.

**Spec:** `docs/superpowers/specs/2026-12-20-master-playlists-design.md`

## Global Constraints

- `MAX_TRACKS_PER_MASTER = 5000`; regular playlists keep `MAX_TRACKS_PER_PLAYLIST = 1000`.
- Migration 53: file `alembic/versions/20261220_53_playlists_is_master.py`, `revision = "20261220_53"`, `down_revision = "20261212_52"`.
- A new route = `_ROUTE_TABLE` in `src/collector/curation_handler.py` + `ROUTES` in `scripts/generate_openapi.py` + `infra/curation_routes_playlists.tf`; then `PYTHONPATH=src .venv/bin/python scripts/generate_openapi.py` and `cd frontend && pnpm api:types`.
- Repository code takes `DataAPIClient`; never import psycopg.
- `.venv` and `pytest` live at the main repo root when in a worktree: use `/Users/roman/Projects/clouder-projects/clouder-core/.venv/bin/python -m pytest` if `.venv/bin/python` is missing here.
- Real-Postgres tests (`tests/db/*_pg.py`) need `TEST_DATABASE_URL`: `docker run -d --rm --name canon-pg -p 55432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg16`, `ALEMBIC_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/postgres PYTHONPATH=src alembic upgrade head`, `export TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:55432/postgres`.
- Worktree has no `frontend/node_modules`: run `cd frontend && pnpm install --frozen-lockfile` once before frontend tasks.
- Frontend copy is English, in `frontend/src/i18n/en.json` under `playlists.*`.
- Commits: Conventional Commits, subject ≤ 50 chars, no AI attribution.
- Telemetry event for merge and the `GET /playlists?is_master=` filter are dropped (plan-time call: nothing consumes the event; the SPA filters masters client-side from its existing list fetch).

## Review Focus

1. Merge into a master that already holds some of the source's tracks — the existing ones must keep their positions, new ones go on top in source order, positions stay contiguous `0..n-1` (Task 2 test `test_merge_skips_existing_and_keeps_their_position`).
2. Spotify playlist with items CLOUDER doesn't know (local files, tracks with null uri, same URI twice) — delta sync must still end with Spotify order == desired order for known URIs (Task 4 planner tests `test_plan_unknown_items_left_in_place`, `test_plan_duplicate_uri_removed_and_reinserted_once`).
3. Dragging a track in a list of 200 loaded out of 600 — the move request carries the absolute index and the tail beyond 200 is untouched (Task 6 test `move sends absolute index`).
4. "Load more" then removing a track — the list must not collapse back to the first 200 (Task 6 test `refetch keeps loaded pages`).
5. Master hitting its cap mid-merge — nothing is written and the error says so (Task 2 test `test_merge_over_cap_raises_and_writes_nothing`).

---

### Task 1: `is_master` flag end-to-end in the backend

**Files:**
- Create: `alembic/versions/20261220_53_playlists_is_master.py`
- Modify: `src/collector/db_models.py` (`Playlist`), `src/collector/curation/playlists_repository.py` (`PlaylistRow`, `_PLAYLIST_SELECT`, `_row`, `create`, `patch`, `append_tracks`), `src/collector/curation/playlists_service.py` (`MAX_TRACKS_PER_MASTER`), `src/collector/curation/schemas.py` (`CreatePlaylistIn`, `PatchPlaylistIn`), `src/collector/curation/routes_playlists.py` (`_playlist_response`, create/patch handlers)
- Test: `tests/unit/test_playlists_migration.py`, `tests/unit/test_playlists_repository.py`, `tests/unit/test_curation_handler_playlists.py`

**Interfaces:**
- Produces: `PlaylistRow.is_master: bool`; `repo.create(..., is_master: bool = False)`; `repo.patch(..., is_master: bool | None = None)`; `CreatePlaylistIn.is_master: bool = False`; `PatchPlaylistIn.is_master: bool | None = None` (counts toward "at least one field"); every playlist JSON response has `"is_master"`; `MAX_TRACKS_PER_MASTER = 5000` in `playlists_service.py`.

- [ ] **Step 1: Write failing tests**
  - `test_migration_53_chain`: revision `"20261220_53"`, down_revision `"20261212_52"`, `upgrade`/`downgrade` callable.
  - `test_create_passes_is_master_and_returns_it`: mock data API returns a row with `"is_master": True`; `repo.create(..., is_master=True).is_master is True` and the INSERT params contain `"is_master": True`.
  - `test_patch_sets_is_master`: patch with only `is_master=True` issues an UPDATE whose SQL contains `is_master = :is_master`.
  - `test_append_tracks_master_cap_is_5000`: a master playlist with 1500 tracks accepts 10 more (no `PlaylistTrackLimitError`); a regular one with 995 + 10 raises.
  - Handler: `POST /playlists` with `{"name":"Deep","is_master":true}` → 201 and body `is_master == true`; `PATCH` with `{"is_master": true}` alone → 200.
- [ ] **Step 2: Run** `pytest tests/unit/test_playlists_migration.py tests/unit/test_playlists_repository.py tests/unit/test_curation_handler_playlists.py -q` → new tests FAIL.
- [ ] **Step 3: Implement.** Migration: `op.add_column("playlists", sa.Column("is_master", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")))`; downgrade drops it. `db_models.Playlist.is_master` same shape. `_PLAYLIST_SELECT` selects `p.is_master`; `create` RETURNING includes `is_master`. `append_tracks` reads `is_master` in its ownership query and picks the cap from it.
- [ ] **Step 4: Run** the same command → PASS; then `pytest -q tests/unit` → no new failures.
- [ ] **Step 5: Commit** `feat(playlists): add is_master flag`

### Task 2: Repository — merge into master and single-track move

**Files:**
- Modify: `src/collector/curation/playlists_repository.py`
- Test: `tests/db/test_playlist_merge_move_pg.py` (real Postgres, see Global Constraints)

**Interfaces:**
- Consumes: Task 1 (`is_master` column, `MAX_TRACKS_PER_MASTER`).
- Produces:
  - `@dataclass(frozen=True) class MergeResult: added_track_ids: list[str]; skipped_track_ids: list[str]`
  - `repo.merge_into_master(*, user_id: str, source_id: str, master_id: str, now: datetime) -> MergeResult`
  - `repo.move_track(*, user_id: str, playlist_id: str, track_id: str, position: int, now: datetime) -> None`
  - Errors: `PlaylistNotFoundError` (either playlist missing / not owned / deleted; for `move_track` also track not in playlist), `InvalidStateError` (target not master, source is master, source == target), `PlaylistTrackLimitError` (cap).

- [ ] **Step 1: Write failing PG tests** (seed users/tracks/playlists with direct INSERTs through the `pg` fixture; see `tests/db/test_tags_repository_pg.py` for seeding style):
  - `test_merge_prepends_in_source_order`: master `[m1,m2]`, source `[s1,s2,s3]` → master order `[s1,s2,s3,m1,m2]`, positions `0..4`, result `added == [s1,s2,s3]`, source `status == 'completed'`.
  - `test_merge_skips_existing_and_keeps_their_position`: master `[m1,s2,m2]`, source `[s1,s2,s3]` → master `[s1,s3,m1,s2,m2]`, `skipped == [s2]`.
  - `test_merge_empty_source_completes_source`: added `[]`, source completed, master unchanged and `needs_republish` unchanged.
  - `test_merge_marks_published_master_dirty`: master with `spotify_playlist_id` set → `needs_republish` true after merge with ≥1 added.
  - `test_merge_rejects_non_master_target`, `test_merge_rejects_master_source`, `test_merge_rejects_same_playlist` → `InvalidStateError`; `test_merge_other_users_playlist_not_found` → `PlaylistNotFoundError`.
  - `test_merge_over_cap_raises_and_writes_nothing`: monkeypatch the cap to 3; master `[m1,m2]`, source `[s1,s2]` → `PlaylistTrackLimitError`, master still `[m1,m2]`, source still `active`.
  - `test_move_track_down`, `test_move_track_up`, `test_move_track_to_zero`, `test_move_track_past_end_clamps`: on `[a,b,c,d]` — move a→2 gives `[b,c,a,d]`; d→1 gives `[a,d,b,c]`; c→0 gives `[c,a,b,d]`; a→99 gives `[b,c,d,a]`; positions contiguous; `needs_republish` set when published.
  - `test_move_unknown_track_not_found` → `PlaylistNotFoundError`.
- [ ] **Step 2: Run** `pytest tests/db/test_playlist_merge_move_pg.py -q` with `TEST_DATABASE_URL` set → FAIL (AttributeError).
- [ ] **Step 3: Implement `merge_into_master`** per spec "API → Repository" steps 1–7 in one `self._data_api.transaction()`. Position shift: `UPDATE playlist_tracks SET position = position + :n WHERE playlist_id = :master` (the `(playlist_id, position)` unique is DEFERRABLE INITIALLY DEFERRED). Insert with `batch_execute` like `append_tracks`. Mark master dirty via `_mark_dirty_if_published` only when `n > 0`. Source: `UPDATE playlists SET status = 'completed', updated_at = :now`.
- [ ] **Step 4: Implement `move_track`**: clamp `position` to `0..count-1`; old = current position; if old < new: `position - 1` for rows in `(old, new]`; if old > new: `position + 1` for rows in `[new, old)`; then set the track to `new`; mark dirty. One transaction.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat(playlists): merge into master and move track`

### Task 3: Routes — merge and move

**Files:**
- Modify: `src/collector/curation/schemas.py`, `src/collector/curation/routes_playlists.py`, `src/collector/curation_handler.py` (`_ROUTE_TABLE` + import), `scripts/generate_openapi.py` (`ROUTES`; add `is_master` to the playlist response schema and create/patch request bodies), `infra/curation_routes_playlists.tf`, `docs/api/openapi.yaml` (generated), `frontend/src/api/schema.d.ts` (generated)
- Test: `tests/unit/test_curation_handler_playlists.py`

**Interfaces:**
- Consumes: Task 2 `merge_into_master`, `move_track`, `MergeResult`.
- Produces:
  - `POST /playlists/{id}/merge` body `MergeIntoMasterIn{master_playlist_id: str}` (extra=forbid) → 200 `{"added": int, "skipped_duplicates": int, "master": <playlist>, "correlation_id": str}`; errors 404 / 422 per Task 2.
  - `POST /playlists/{id}/tracks/move` body `MoveTrackIn{track_id: str, position: int (>= 0)}` → 204.

- [ ] **Step 1: Write failing handler tests** (follow the file's existing FakeRepo/monkeypatch pattern): merge 200 shape; merge InvalidStateError → 422 `invalid_state`; merge missing → 404; move 204; move negative position → 422; move missing → 404.
- [ ] **Step 2: Run** `pytest tests/unit/test_curation_handler_playlists.py -q` → FAIL.
- [ ] **Step 3: Implement** handlers `_handle_merge_into_master`, `_handle_move_playlist_track` (log `playlist_merged` with `added`, `skipped`; `playlist_track_moved`), register in `_ROUTE_TABLE`, `ROUTES`, and the tf route list.
- [ ] **Step 4: Regenerate** `PYTHONPATH=src .venv/bin/python scripts/generate_openapi.py` and `cd frontend && pnpm api:types`; `git diff --stat` shows both generated files changed.
- [ ] **Step 5: Run** `pytest -q tests/unit` → PASS (includes any openapi/route-consistency tests).
- [ ] **Step 6: Commit** `feat(api): add playlist merge and move routes`

### Task 4: Spotify publish — delta sync

**Files:**
- Create: `src/collector/curation/spotify_playlist_sync.py`
- Modify: `src/collector/curation/spotify_user_client.py`, `src/collector/curation/playlists_publish_service.py`
- Test: `tests/unit/test_spotify_playlist_sync.py`, `tests/unit/test_spotify_user_client.py`, `tests/unit/test_playlists_publish_service.py`

**Interfaces:**
- Produces:
  - Ops (frozen dataclasses in `spotify_playlist_sync.py`): `RemoveOp(uris: list[str])`, `MoveOp(range_start: int, insert_before: int)`, `InsertOp(position: int, uris: list[str])`.
  - `plan_spotify_sync(current: list[str | None], desired: list[str]) -> list[RemoveOp | MoveOp | InsertOp]` — pure.
  - `apply_ops(current: list[str | None], ops) -> list[str | None]` — pure simulator with Spotify semantics (remove = all occurrences; move = single item `range_length=1`; insert at index), used by tests and as the planner's contract.
  - Client: `get_playlist_uris(id) -> list[str | None]` (every item in order, `None` when `track` is null; uses `fields=items(track(uri)),next`), `add_tracks_at(id, uris, position)` (POST `/tracks` with `{"uris", "position"}`), `remove_tracks(id, uris)` (DELETE `/tracks` with `{"tracks": [{"uri": u}]}`), `move_range(id, range_start, insert_before)` (PUT `/tracks` with `range_length: 1`).

- [ ] **Step 1: Write failing planner tests.** Each asserts `apply_ops(current, plan) == desired` for known URIs, plus the op count shown:
  - `test_plan_noop`: equal lists → `[]`.
  - `test_plan_prepend`: current `[c,d]`, desired `[a,b,c,d]` → exactly `[InsertOp(0, [a,b])]`.
  - `test_plan_remove_middle`: `[a,b,c]` → `[a,c]` → exactly `[RemoveOp([b])]`.
  - `test_plan_reorder_one`: `[a,b,c,d]` → `[d,a,b,c]` → exactly one `MoveOp(3, 0)`.
  - `test_plan_duplicate_uri_removed_and_reinserted_once`: `[a,b,a]` → `[a,b]` ends `[a,b]`.
  - `test_plan_unknown_items_left_in_place`: current `["spotify:local:x", a, None, b]`, desired `[b, a]` → the local URI is removed (a URI not in desired), the `None` item stays (it can't be addressed), and `[u for u in result if u is not None] == [b, a]`.
  - `test_plan_batches_of_100`: inserting 250 new URIs yields 3 `InsertOp`s (100/100/50) at positions 0/100/200; removing 150 yields 2 `RemoveOp`s.
- [ ] **Step 2: Run** `pytest tests/unit/test_spotify_playlist_sync.py -q` → FAIL.
- [ ] **Step 3: Implement the planner.** Algorithm (decided here, not left open):
  1. `dups` = URIs occurring >1 in current; `remove` = URIs in current that are not None and (not in desired or in dups); emit `RemoveOp`s (≤100 each).
  2. `work` = current minus removed URIs (None kept).
  3. `present` = desired filtered to URIs in `work`. Selection pass over `present`: keep index `i` over `work` positions holding desired URIs; when the URI at the expected slot differs, find it at `j > i`, emit `MoveOp(j, i)`, update `work`. (`None` slots are skipped and drift to the tail.)
  4. Walk desired left to right; each maximal run of URIs not in `work` at desired index `k` → `InsertOp(k, run)` split into ≤100 chunks with increasing positions; update `work`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Client methods + tests** in `test_spotify_user_client.py` (assert method, URL, JSON body for each of the four methods). Run → PASS.
- [ ] **Step 6: Wire into `PlaylistsPublishService.publish`:** when the playlist already has a Spotify id and `update_playlist` succeeded, replace `replace_tracks`/`append_tracks` with `get_playlist_uris` → `plan_spotify_sync` → execute ops in order. First publish and orphan recreation keep replace + append. Add `# ponytail: synchronous publish; listing ~50 pages at 5000 tracks nears the 29 s API budget — move to an SQS worker + status polling when masters get there.` Update `test_playlists_publish_service.py`: republish calls no `replace_tracks`; it calls `add_tracks_at(target, [new], 0)` for a prepend fixture; first publish still calls `replace_tracks`.
- [ ] **Step 7: Run** `pytest -q tests/unit` → PASS.
- [ ] **Step 8: Commit** `feat(publish): sync Spotify playlists by delta`

### Task 5: YouTube publish — insert at position

**Files:**
- Modify: `src/collector/curation/youtube_data_api_client.py` (`add_items`), `src/collector/curation/ytmusic_publish_service.py`
- Test: `tests/unit/test_ytmusic_publish_service.py` (+ client test file if one exists for `add_items`)

**Interfaces:**
- Produces: `add_items(playlist_id: str, video_ids: list[str], positions: list[int] | None = None)` — when given, each insert body carries `snippet.position`.

- [ ] **Step 1: Failing test** `test_incremental_prepend_makes_no_moves`: existing `[c,d]`, desired `[a,b,c,d]` → `add_items` called with positions `[0,1]`, `move_item` never called.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement:** in the incremental branch compute each new video's index in `video_ids`, insert in ascending order passing `min(index, current_len)` so YouTube never gets an out-of-range position; the existing reorder pass stays as the safety net. Same `ponytail:` publish-budget comment as Task 4.
- [ ] **Step 4: Run** `pytest -q tests/unit` → PASS.
- [ ] **Step 5: Commit** `perf(ytmusic): insert new items at position`

### Task 6: SPA — paged track list and single-track moves

**Files:**
- Modify: `frontend/src/features/playlists/hooks/usePlaylistTracks.ts`, `frontend/src/features/playlists/hooks/useReorderPlaylistTracks.ts` (replace with move semantics; rename file to `useMovePlaylistTrack.ts`), `frontend/src/features/playlists/components/PlaylistTracksList.tsx`, `frontend/src/features/playlists/routes/PlaylistDetailPage.tsx`, `frontend/src/i18n/en.json`
- Test: `frontend/src/features/playlists/hooks/__tests__/usePlaylistTracks.test.tsx`, `.../hooks/__tests__/useMovePlaylistTrack.test.tsx`, existing detail-page tests updated; `frontend/src/features/playlists/components/PlaylistTracksList.browser.test.tsx` (drag)

**Interfaces:**
- Consumes: Task 3 `POST /playlists/{id}/tracks/move`.
- Produces:
  - `usePlaylistTracks(id)` returns the TanStack `UseQueryResult<PaginatedPlaylistTracks>` (cache shape unchanged — every hook using `playlistTracksKey` keeps working) **plus** `{ loadMore(): void; hasMore: boolean; isLoadingMore: boolean }`. Implementation decided: hook holds `pages` in state; `queryFn` fetches pages `0..pages-1` (200 each, sequential) and concatenates into one `{items, total, limit, offset: 0}`; `loadMore` bumps `pages` and refetches. So invalidations refetch all loaded pages.
  - `useMovePlaylistTrack(playlistId): { move(trackId: string, position: number): void }` — optimistic `arrayMove` in the cache, requests serialized in call order (promise chain), on error invalidate + toast `playlists.toast.generic_error`.
  - `PlaylistTracksList` prop `onMove(trackId: string, newIndex: number)` replaces `onReorder(ids)`. Keep `DragOverlay`, `dropAnimation={null}`, `animateLayoutChanges={() => false}`.

- [ ] **Step 1: Failing tests:** `refetch keeps loaded pages` (mock 450-track playlist: after `loadMore` twice items length 450, after invalidate still 450, `hasMore` false); `move sends absolute index` (cache of 200 loaded, move track at 5 to 150 → request body `{track_id, position: 150}`, cache reordered); `moves are sent in order` (two quick moves → two requests in call order); detail page shows "Load more" when `items.length < total` and hides it otherwise.
- [ ] **Step 2: Run** `cd frontend && pnpm test` → FAIL.
- [ ] **Step 3: Implement** per Interfaces; "Load more (N left)" `Button` under the list; header shows `total`. Drag disabled while search filter active (existing behaviour).
- [ ] **Step 4: Run** `pnpm typecheck && pnpm lint && pnpm test` → PASS; `pnpm test:browser` for the drag test → PASS.
- [ ] **Step 5: Commit** `feat(playlists): page tracks and move one at a time`

### Task 7: SPA — master switch, masters section, merge

**Files:**
- Modify: `frontend/src/features/playlists/lib/playlistTypes.ts` (`is_master`), `components/PlaylistFormDialog.tsx`, `routes/PlaylistsListPage.tsx`, `components/PlaylistsTable.tsx` / `PlaylistRow.tsx`, `routes/PlaylistDetailPage.tsx`, `hooks/useCreatePlaylist.ts`, `hooks/usePatchPlaylist.ts`, `frontend/src/i18n/en.json`
- Create: `hooks/useMergeIntoMaster.ts`, `components/MergeIntoMasterButton.tsx`, `components/MasterBadge.tsx`
- Test: `components/__tests__/MergeIntoMasterButton.test.tsx`, `components/__tests__/PlaylistFormDialog.test.tsx` (extend), `routes/__tests__/PlaylistsListPage.test.tsx` (extend)

**Interfaces:**
- Consumes: Task 3 merge route and `is_master` on playlist JSON.
- Produces: `useMergeIntoMaster(sourceId)` → mutation `(masterId: string) => Promise<{added: number; skipped_duplicates: number; master: Playlist}>`; on success invalidates `['playlists']`, `playlistTracksKey(masterId)`, `playlistDetailKey(sourceId)`.

- [ ] **Step 1: Failing tests:**
  - Form: "Master playlist" switch submits `is_master: true` on create and on edit.
  - List page: masters render in a "Masters" section above the rest with a "Master" badge and `"<n> / 5000"` count; non-masters render below as before.
  - Merge button: hidden on a master and when the user has no masters; menu lists only masters (from `usePlaylists({ limit: 200 })` filtered by `is_master`); confirm modal text `Add {{count}} tracks to the top of {{name}}? This playlist will be marked completed.`; on success notification `Added {{added}}, {{skipped}} were already there` with an "Open master" action navigating to `/playlists/<masterId>`; shown on completed playlists too.
  - Error 422 `invalid_state` / `playlist_track_limit` → red toast with the server message.
- [ ] **Step 2: Run** `pnpm test` → FAIL.
- [ ] **Step 3: Implement** per tests; the master's detail page shows the same badge; badge reuses Mantine `Badge` (monochrome, like `StatusBadge`).
- [ ] **Step 4: Run** `pnpm typecheck && pnpm lint && pnpm test && pnpm test:browser` → PASS.
- [ ] **Step 5: Commit** `feat(playlists): master playlists UI and merge`

### Task 8: Docs, graph, PR

- [ ] Add a short "Master playlists" section to the playlists doc under `docs/frontend/` or `docs/backend/` (whichever already describes publish; `grep -rl "needs_republish" docs`), noting merge semantics and Spotify delta sync.
- [ ] `graphify update .` and commit the refreshed `graphify-out/`.
- [ ] Full checks: `pytest -q`, `cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm test:browser`.
- [ ] Push `feat/master-playlists`, open PR (title/body via `caveman:caveman-commit`), watch checks, merge with `gh pr merge --merge`.
