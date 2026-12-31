# Public page track notes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "About the track" in the public page's player: artist and label lines and five similar tracks for every episode track.

**Architecture:** Two tables hold what is prepared ahead (similar tracks per track, Russian lines per artist or label). The label-enrichment worker prepares them on a `page_notes` message; saving an episode, Preview and Update page send it when something is missing. Publishing only reads, and writes one JSON file per episode that the player loads on the first play.

**Tech Stack:** Python 3.12, PostgreSQL + pgvector, DeepSeek through the OpenAI SDK (already wired), plain JS/CSS page, React 19 + Mantine 9.

**Spec:** `docs/superpowers/specs/2026-12-31-public-page-track-notes-design.md`

## Global Constraints

- Preview and Update page never wait for notes and never fail because of them. Whole run under 30 s.
- Same ranking as `/similar`: same style, own keeps first, never AI-flagged; five; only tracks with a video.
- A corrected line is never translated over; a hidden line stays hidden. No translation: the English text.
- The compared number is real, rounded down to a thousand.
- The page keeps its CSP: own files only, no inline styles or scripts; everything escaped (`textContent` in JS).
- Nothing says how the analyzer gets audio (ADR-0030). No AI attribution in commits.
- API routes are registered in three places: `_ROUTE_TABLE`, `scripts/generate_openapi.py`, `infra/curation_routes_public_page.tf`.

## Review Focus

- A visitor taps track after track quickly: the panel shows the last tapped one, not the last loaded. (Task 4)
- The notes file fails to load: the button stays hidden, the track plays, the next tap tries again. (Task 4)
- The model returns fewer lines, another order, English or empty text: good lines are kept, bad ones stay missing. (Task 2)
- A track is analyzed after its episode was saved: it gets similar tracks at the next Preview; until then no endless warning. (Task 1)
- An unpronounceable mess in artist, label or description text (`</script>`, quotes) cannot break the page. (Task 3)

---

### Task 1: Storage and the similar tracks of an episode

**Files:**
- Create: `alembic/versions/20261231_57_public_page_notes.py`, `src/collector/public_page/notes.py`
- Modify: `src/collector/db_models.py`, `src/collector/similar_tracks.py`, `src/collector/public_page/model.py`, `src/collector/public_page/repository.py`
- Test: `tests/db/test_public_page_notes_pg.py`, `tests/db/test_user_deletion_pg.py`, `tests/unit/test_public_page_model.py`

**Interfaces:**
- Produces tables `public_page_similar(user_id FK, track_id FK cascade, similar_ids JSONB, compared INTEGER, created_at; PK user_id+track_id)` and `public_page_lines(user_id FK, kind 'artist'|'label', entity_id, source TEXT, ru TEXT NULL, edited BOOL, hidden BOOL, updated_at; PK user_id+kind+entity_id)`.
- `SimilarTracksRepository.nearest(*, track_ids: list[str], style_id: str, user_id: str, limit: int = 5) -> tuple[dict[str, list[str]], int]`: neighbours by seed id, and how many videos were compared.
- `model.Line(name: str, text: Text)`, `model.Notes(lines: tuple[Line, ...], similar: tuple[Track, ...], compared: int)`; `Track.notes: Notes | None = None`; `PageData.notes_pending: int = 0`, not part of `page_digest`.
- `notes.NotesStore(data_api)`: `load(user_id) -> tuple[dict[str, Notes], int]`, `count_similar(user_id, now) -> int`, `untranslated(user_id) -> list[LineRow]`, `save_translations(user_id, {(kind, id): (source, ru)}, now)`, `list_lines(user_id) -> list[LineRow]`, `save_line(user_id, kind, entity_id, ru: str | None, hidden: bool, now) -> LineRow | None`.
- `notes.LineRow(kind, id, name, en, ru, edited, hidden)`.

- [ ] Step 1: failing DB tests: `nearest` gives the same five as `for_track(...)["items"][:5]` on the similar-tracks test world, for several seeds at once; `load` before and after `count_similar`; a neighbour flagged as AI makes its track pending and the recount drops it; a track without a vector is never pending; lines follow artists-then-label order, skip hidden ones and empty taglines, fall back to English; a changed tagline is untranslated again unless edited; clearing a corrected line returns it to the translator; user deletion covers both tables.
- [ ] Step 2: run on a throwaway pgvector container: FAIL (no module, no tables).
- [ ] Step 3: implement. `nearest`: take the style's vectors once (`MATERIALIZED`), the 100 nearest videos per seed in a `LATERAL`, drop flagged videos, keep the nearest 50, order by keep group then distance, take `limit`.
- [ ] Step 4: DB and unit tests PASS; `alembic upgrade head`, `downgrade -1`, `upgrade head` clean.
- [ ] Step 5: commit `feat(public-page): store track notes`.

### Task 2: Preparing notes in the background

**Files:**
- Create: `src/collector/public_page/notes_job.py`
- Modify: `src/collector/label_enrichment_handler.py`, `src/collector/public_page/publish.py`, `src/collector/curation/deps.py`, `src/collector/curation/routes_public_page.py`
- Test: `tests/unit/test_public_page_notes_job.py`, `tests/unit/test_label_enrichment_worker.py`, `tests/unit/test_public_page_publish.py`, `tests/unit/test_curation_handler_public_page.py`

**Interfaces:**
- Consumes: `NotesStore`.
- Produces: `notes_job.request(user_id: str) -> None` (best effort, message `{"type": "page_notes", "user_id": ...}` to `LABEL_ENRICHMENT_QUEUE_URL`); `notes_job.run(store, client, user_id, now, model="deepseek-v4-flash") -> None`; `notes_job.translate(client, model, lines: list[LineRow]) -> dict[tuple[str, str], tuple[str, str]]`; `Publisher(..., request_notes: Callable[[str], None])`.

- [ ] Step 1: failing tests: `translate` maps answers by id, drops empty, non-Cyrillic, over-200-character and unknown ones, and sends batches of 40; `run` stores similar tracks even when the model fails, then raises; the worker runs `page_notes` and still enriches labels; Preview and publish warn `notes_pending` ("Notes for 3 tracks are being prepared. Preview again in a minute.") and request the job only when something is missing; a failed request changes nothing; saving an episode requests the job.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS. Step 5: commit `feat(public-page): prepare notes in background`.

### Task 3: Notes in the built page

**Files:**
- Modify: `src/collector/public_page/render.py`
- Test: `tests/unit/test_public_page_render.py`

**Interfaces:**
- Consumes: `Track.notes`.
- Produces: `assets/notes-<number>.<hash>.json`, an array aligned with the tracks, each `null` or `{"lines": [[name, ru, en]], "similar": [[title, artists, spotify, video, start]], "compared": 37000}`; `tracks.json` becomes `{"tracks": [...], "notes": {"3": "/assets/notes-3...json"}}`; `<body data-notes>` for the open episode; player markup `#more` (button, hidden), `#about` (panel, hidden), `#lines`, `#like`, `#similar`, `#why`.

- [ ] Step 1: failing tests: file content and alignment; no file and no attribute for an episode without notes; similar tracks without a video are left out; hostile text stays inert; preview prefix works. Steps 2-5 as above, commit `feat(public-page): ship notes with the page`.

### Task 4: "About the track" in the player

**Files:**
- Modify: `src/collector/public_page/assets/page.js`, `page.css`, `scripts/preview_public_page.py` (sample notes, one long)
- Test: `frontend/public-page-tests/page.spec.ts`

- [ ] Step 1: failing browser tests: the button opens and closes the panel, Escape closes the panel first, closing the player closes both; five similar play in turn with their own links while the panel stays about the episode's track; a found track of another episode has its own notes; no notes, no button; quick taps show the last track; a failed file keeps playback and retries on the next tap; nothing sticks out at 320 px with the panel open, and the panel fits between the top of the screen and the player; the language switch works inside the panel.
- [ ] Steps 2-4, then screenshots at 320, 390, 1280 px read by eye. Step 5: commit `feat(public-page): show notes in the player`.

### Task 5: Editing the lines in CLOUDER

**Files:**
- Modify: `src/collector/curation/routes_public_page.py`, `src/collector/curation_handler.py`, `src/collector/curation/__init__.py`, `infra/curation_routes_public_page.tf`, `scripts/generate_openapi.py`, `docs/api/openapi.yaml`, `frontend/src/api/schema.d.ts`, `frontend/src/features/publicPage/*`, `frontend/src/i18n/en.json`, `frontend/src/demo/*`
- Create: `frontend/src/features/publicPage/components/LinesEditor.tsx`
- Docs: ADR-0033, `docs/data/data-model.md`, `docs/privacy.md`, `docs/ops/deploy.md`, `docs/frontend/features.md`, graphify refresh
- Test: `tests/unit/test_curation_handler_public_page.py`, `frontend/src/features/publicPage/components/__tests__/LinesEditor.test.tsx`

**Interfaces:**
- `GET /admin/public-page/lines` → `{"items": [PublicPageLine]}`; `PUT /admin/public-page/lines/{kind}/{id}` with `{"ru": str | null (≤200), "hidden": bool}` → `PublicPageLine {kind, id, name, en, ru, edited, hidden}`; 404 `page_line_not_found`. An empty `ru` gives the line back to the translator.

- [ ] Step 1: failing tests: both routes for admin and owner only, 422 for a long text, 404 for an unknown line; the editor is closed by default, shows the count, saves a corrected text and the switch, shows the refusal.
- [ ] Steps 2-5, commit `feat(public-page): edit the description lines`.
