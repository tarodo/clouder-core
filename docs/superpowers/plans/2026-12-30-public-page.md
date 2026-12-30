# Public Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A static public page (themes, current episode, track search with free listening) that the owner publishes from CLOUDER with one button.

**Architecture:** A new package `src/collector/public_page/` holds four layers: `repository` (SQL), `model` (dataclasses, validation, digest), `render` (pure data → files) and `publish` (checks, covers, S3, CloudFront). Admin routes in the curation Lambda call them. A separate S3 bucket and CloudFront distribution serve the files; the SPA gets an admin page and an episode form.

**Tech Stack:** Python 3.12 (stdlib templates, boto3, requests, pydantic), PostgreSQL + Alembic, plain HTML/CSS/JS, Terraform, React 19 + Mantine 9.

**Spec:** `docs/superpowers/specs/2026-12-30-public-page-design.md`; look: `2026-12-30-public-page-mockup.html` beside it.

**Execution:** native, in this session (owner said to start right after the plan).

## Global Constraints

- The page makes no API or database call at view time, and no third-party request before a tap.
- Repository code takes a `DataAPIClient`; no `psycopg` import. Foreign keys are single-column.
- Every route is admin-only (403 `admin_required`) and registered in `_ROUTE_TABLE`, `scripts/generate_openapi.py`, `infra/`. A second admin gets 403 `public_page_owned`.
- YouTube player at least 200x200 px, visible; starts at 0:40, or 0:00 when the track is under 90 s.
- Russian only for `ru`/`ru-*` browsers, otherwise English; without JavaScript English.
- Tagline "Лучший DnB недели" / "The best DnB of the week". Not-found text "Такого трека в выпусках нет. Попробуй имя артиста."
- Write order: assets and covers → episode pages and `404.html` → `index.html` → delete removed pages → invalidate.
- The build fits the Lambda's 30 s. Tracks of all episodes come from one query.
- No new runtime dependency. Comments and docs never say how the analyzer gets audio (ADR-0030).
- Commits: Conventional Commits, no AI attribution. Gates: ruff, mypy, pytest with coverage, `pnpm typecheck/lint/test/build`, `terraform fmt/validate`.

## Review Focus

- Instagram's and TikTok's built-in browsers may block `localStorage`: the page and the language switch must still work. (Task 2)
- A catalogue title with `</script>`, quotes or `&` must show as text, in HTML and in the search data. (Task 2)
- A viewer types "zeta fortune" or "nkz get": words in any order and accents must still find the track. (Task 2)
- An episode marked, then its playlist deleted: the number is free again and the page drops the episode. (Tasks 1, 3)
- S3 or YouTube fails half-way through publishing: the old `/` stays intact and the owner sees why. (Task 3)

---

### Task 1: Data

**Files:**
- Create: `alembic/versions/20261230_56_public_page.py`, `src/collector/public_page/{__init__,model,repository}.py`
- Modify: `src/collector/db_models.py`, `src/collector/curation/playlists_repository.py` (`patch`, `soft_delete`), `src/collector/curation/__init__.py` (errors)
- Test: `tests/unit/test_public_page_model.py`, `tests/db/test_public_page_pg.py`

**Interfaces — produces:**
- Tables per the spec, plus `public_pages.singleton BOOLEAN NOT NULL DEFAULT TRUE UNIQUE CHECK (singleton)` (one site) and `published_digest TEXT NULL`.
- `model.py`: frozen dataclasses `Text(ru, en)`, `Theme(playlist_id, name, color, description: Text, spotify_playlist_id, ytmusic_playlist_id)`, `Track(title, artists, spotify_id, video_id, length_ms)`, `Episode(playlist_id, playlist_name, number, date, title: Text, picked_from, youtube_video_id, spotify_playlist_id, ytmusic_playlist_id, needs_republish, tracks: tuple[Track, ...])`, `PageData(tagline: Text, socials: dict[str, str], themes: tuple[Theme, ...], episodes: tuple[Episode, ...])` with episodes newest first; `parse_youtube_id(value: str) -> str | None`; `track_title(title, mix_name) -> str`; `page_digest(data: PageData, assets: str) -> str`.
- pydantic `PageSettingsIn` (themes: exactly 3 slots, `ThemeIn | None`) and `EpisodeIn` in `model.py`.
- `PublicPageRepository(data_api)`: `get_page(user_id) -> PageRow | None`, `save_settings(user_id, settings: dict, now)`, `ensure_owner(user_id)`, `list_episodes(user_id) -> list[EpisodeRow]`, `save_episode(user_id, playlist_id, episode: EpisodeIn, now)`, `delete_episode(user_id, playlist_id) -> bool`, `load(user_id) -> PageData`, `mark_published(user_id, digest, now)`; `create_default_public_page_repository()`.
- Errors: `PublicPageOwnedError` (403 `public_page_owned`), `EpisodeNumberTakenError` (409 `episode_number_taken`), `PublicPageNotReadyError(problems)` (422 `public_page_not_ready`), `PublicPageNotConfiguredError` (503 `public_page_not_configured`), `PublicPageBuildError` (502 `public_page_build_failed`).

- [ ] **Step 1: Unit tests** — `parse_youtube_id` accepts `watch?v=`, `youtu.be/`, `/shorts/`, `/live/`, `/embed/`, `m.` and `music.` hosts, a bare id; rejects `https://evil.com/watch?v=Q4L8aXnnhno`, a playlist URL, `""`. `track_title("Blackout", "Futurebound Remix") == "Blackout (Futurebound Remix)"`; `"Original Mix"` and a mix already in the title add nothing. `PageSettingsIn` rejects: a non-hex colour, a colour under 4.5:1 against `#0c0c0c`, a theme name over two words or 20 characters, a social URL that isn't https on its own host, the same playlist in two slots. `page_digest` is stable and changes with a track.
- [ ] **Step 2: Real-Postgres tests** — save and read settings; second user → `PublicPageOwnedError`; duplicate number → `EpisodeNumberTakenError`; a master as an episode → `InvalidStateError`; `patch(is_master=True)` on an episode → `InvalidStateError`; soft delete frees the number; `load` returns tracks in playlist order with the `ytmusic` id from `vendor_track_map`, artists in role order and no deleted playlist; `delete_user` removes both rows.
- [ ] **Step 3: Run both, see them fail** — `pytest tests/unit/test_public_page_model.py -q`; `TEST_DATABASE_URL=… pytest tests/db/test_public_page_pg.py -q`.
- [ ] **Step 4: Implement.** Theme playlists are read by id and must belong to the user and be masters; a slot whose playlist is gone is dropped by `load` and reported by Task 3.
- [ ] **Step 5: Run green, upgrade/downgrade/upgrade the migration, commit** `feat(public-page): store settings and episodes`.

### Task 2: The page

**Files:**
- Create: `src/collector/public_page/render.py`, `src/collector/public_page/assets/{page.css,page.js,lang.js,avatar.jpg,fonts/*.woff2,fonts/OFL-*.txt}`, `scripts/preview_public_page.py`, `frontend/public-page-tests/page.spec.ts`, `frontend/vitest.public-page.config.ts`
- Modify: `frontend/package.json` (`test:public-page`)
- Test: `tests/unit/test_public_page_render.py`

**Interfaces:**
- Consumes: `PageData`.
- Produces: `SiteFile(path: str, body: bytes, content_type: str, immutable: bool)`; `Cover(full: bytes, thumb: bytes)`; `Site(assets: list[SiteFile], pages: list[SiteFile], index: SiteFile)`; `build_site(data, covers: dict[str, Cover], site_url: str, prefix: str = "") -> Site`; `ASSETS_DIGEST: str`. With a prefix (`_preview/<token>`) pages move under it, links between pages keep it, and `<meta name="robots" content="noindex">` is added; assets stay at the root.

Decisions: both languages are in the HTML as `<span lang="ru">`/`<span lang="en">` and CSS hides one by `html[lang]`; `lang.js` runs in `<head>` so nothing flashes. Theme colours are appended to the CSS (`.t1{--c:#…}`), so the CSP needs no inline styles. Tracks of the current episode are in the HTML; all tracks are in `assets/tracks.<hash>.json`, fetched on search focus.

- [ ] **Step 1: Unit tests** — index shows the highest number; `/2` lists the others under "Другие выпуски"; one episode → no past section; `"20 треков из 500, 26 декабря"`, `"1 трек"`, `"2 трека"`, `"21 трек"`, `"1 track"`, year shown when it differs from the newest episode's; missing ids drop the button; a track without a video has no play control but keeps its links; `</script>`, `"` and `&` are escaped in HTML and JSON; no `http` URL in any `src` or stylesheet `url()`; hashed names change with content; `og:image` is absolute; empty theme slot and empty social are absent.
- [ ] **Step 2: See them fail**, implement `render.py`, port the mockup into the assets, see them pass.
- [ ] **Step 3: Browser tests** against `scripts/preview_public_page.py` (builds sample data into a directory; `--serve PORT` serves it with the same `/3` mapping and headers as production): phone 390 px and desktop 1280 px have no horizontal page scroll; letters over the record take the sleeve colour; search `zeta fortune` finds "Zeta Ceti"; a track from another episode shows its label; tapping a track opens a player frame ≥ 200x200 with `start=40`, right Spotify and YT Music links; starting a track removes the episode video and back; language switch survives a reload and works when `localStorage` throws; `ru-RU` starts Russian, `uk-UA` English; JavaScript off shows English, all tracks and links; no request leaves the origin before a tap.
- [ ] **Step 4: Look at phone and desktop screenshots next to the mockup.** Check that the real tracks play on `youtube-nocookie.com`.
- [ ] **Step 5: Commit** `feat(public-page): render the static page`.

### Task 3: Publishing

**Files:**
- Create: `src/collector/public_page/publish.py`
- Modify: `src/collector/settings.py` (`PublicPageSettings`: `PUBLIC_PAGE_BUCKET`, `PUBLIC_PAGE_DISTRIBUTION_ID`, `PUBLIC_PAGE_URL`), `src/collector/logging_utils.py` if a field is missing
- Test: `tests/unit/test_public_page_publish.py`

**Interfaces — produces:** `Issue(code: str, message: str)`; `Report(problems: list[Issue], warnings: list[Issue])`; `check(data, page) -> Report` (no network); `Publisher(repo, s3, cloudfront, http, settings)` with `preview(user_id) -> tuple[str | None, Report]` and `publish(user_id, now) -> tuple[str, Report]`.

- [ ] **Step 1: Tests with fakes** — each problem from the spec blocks and all are listed together; `needs_republish` and missing matches only warn, naming tracks; oEmbed 404 blocks, 500 and timeout warn, and only themes and the newest episode are asked; cover falls back `maxresdefault` → `sddefault` → `hqdefault`, none → `PublicPageBuildError` and nothing written; `index.html` is the last page written; an S3 error on an episode page leaves `index.html` unwritten and nothing deleted; page of a removed episode is deleted, `_preview/` and `assets/` are not; `/*` is invalidated once; HTML gets `max-age=60`, assets `immutable`; `mark_published` runs only after success; preview writes no `index.html` at the root and doesn't invalidate.
- [ ] **Step 2: See them fail, implement, see them pass.** Network calls and uploads inside one group run in a thread pool; each HTTP call has a 5 s timeout.
- [ ] **Step 3: Commit** `feat(public-page): publish to S3 safely`.

### Task 4: API

**Files:**
- Create: `src/collector/curation/routes_public_page.py`, `infra/curation_routes_public_page.tf`
- Modify: `src/collector/curation_handler.py`, `src/collector/curation/{deps,http}.py`, `scripts/generate_openapi.py`, generated `docs/api/openapi.yaml` and `frontend/src/api/schema.d.ts`
- Test: `tests/unit/test_curation_handler_public_page.py`, existing `tests/contract/test_route_consistency.py`

**Interfaces — produces** (JSON):
- `GET /admin/public-page` → `{settings, episodes: [{playlist_id, playlist_name, number, date, title_ru, title_en, picked_from, youtube_url, track_count}], next_number, url, last_published_at, changed, problems: [{code, message}], warnings: […]}`
- `PUT /admin/public-page` (settings) → same body. `POST …/preview` → `{url: string | null, problems, warnings}`. `POST …/publish` → `{url, warnings, last_published_at}`; not ready → 422 with `problems`.
- `PUT /playlists/{id}/episode` → the episode; `DELETE` → 204, 404 when it isn't one.

- [ ] **Step 1: Tests** — non-admin gets 403 on all six; happy path of each; 422 carries `problems`; bad YouTube link 422; unset bucket 503.
- [ ] **Step 2: See them fail, implement, regenerate OpenAPI and types, see them pass with the contract test.**
- [ ] **Step 3: Commit** `feat(public-page): add admin routes`.

### Task 5: Hosting

**Files:**
- Create: `infra/public_page.tf`
- Modify: `infra/{curation,lambda_roles,variables,outputs}.tf`, `infra/bootstrap/{deploy-role-policy.json,README.md}`, `tests/unit/test_deploy_role_policy.py`
- Test: `tests/unit/test_public_page_infra.py`

- [ ] **Step 1: Tests** — bucket blocks public access; `_preview/` expires after 1 day; CSP is enforced and has no `unsafe-inline`; curation role: put/get/delete on this bucket, list on it, invalidation on this distribution only; `public_page_domain` defaults to `""` and every ACM/Route 53 resource is counted off then; TLS `TLSv1.2_2021` with a domain; deploy policy has no `route53domains`. Run the CloudFront function in Node: `/` → `/index.html`, `/3` and `/3/` → `/3/index.html`, `/assets/x.css` unchanged, `www.` host → 301 to the bare domain.
- [ ] **Step 2: See them fail, implement, `terraform fmt -check` and `validate`, see them pass.** 403 and 404 from S3 serve `/404.html` with status 404.
- [ ] **Step 3: Commit** `feat(infra): host the public page`.

### Task 6: CLOUDER screens

**Files:**
- Create: `frontend/src/features/publicPage/{lib/types.ts,hooks/usePublicPage.ts,components/{EpisodePanel,PublishControls,SettingsForm}.tsx,routes/AdminPublicPage.tsx}` with tests in `__tests__`
- Modify: `routes/router.tsx`, `admin/routes/AdminLayout.tsx`, `playlists/routes/PlaylistDetailPage.tsx`, `playlists/lib/parseYtVideoId.ts` (`/shorts/`, `/live/`), `i18n/en.json`, `demo/`

- [ ] **Step 1: Tests** — the panel is absent for non-admins and masters; defaults: next number, today, "В поисках дропа, выпуск 04" / "In Search of the Drop 04"; changing the number updates an untouched title only; saving sends the right body; unmarking asks first; publish failure lists the problems; preview opens its tab before the request so pop-up blockers allow it; deleting an episode's playlist mentions the page; settings form prefills and saves three slots.
- [ ] **Step 2: See them fail, implement, see them pass; `pnpm typecheck && pnpm lint && pnpm test && pnpm build`, `pnpm test:browser`.**
- [ ] **Step 3: Look at both screens in a real browser (demo build). Commit** `feat(frontend): edit and publish the public page`.

### Task 7: Docs, review, delivery

- [ ] **Step 1:** ADR-0033 (static page built on demand), `docs/architecture.md`, `docs/ops/deploy.md` (press the button after a page change; connecting the domain; the owner's policy command), `docs/privacy.md`, `CLAUDE.md` pointer.
- [ ] **Step 2:** All gates; Lambda package builds and contains the assets; refresh graphify.
- [ ] **Step 3:** Fresh whole-branch review; fix what it finds.
- [ ] **Step 4:** PR, watch checks, merge (owner's standing rule), watch the deploy.
- [ ] **Step 5:** Fill in the settings and episode 03, publish, check the live page. The owner checks a real iPhone and Android, including inside Instagram and TikTok, before the address goes into profiles.
