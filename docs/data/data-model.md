# Data model

PostgreSQL 16 (RDS instance `clouder-prod-postgres`), database `clouder`. All PKs are UUID (String(36)). Timestamps are `TIMESTAMPTZ`.

Source: `src/collector/db_models.py`.

---

## Domain map

```
External sources (Beatport, Spotify)
        |
        v
   Source layer          raw representation
   ─────────────         before canonicalization
   ingest_runs
   source_entities
   source_relations
        |
        | identity_map  (source × entity_type × external_id) → clouder_id
        v
   Canonical layer       de-duplicated, vendor-neutral
   ─────────────
   clouder_labels
   clouder_styles
   clouder_artists
   clouder_albums
   clouder_tracks
   clouder_track_artists
        |
        v
   Enrichment            label/artist research; vendor match cache
   ─────────────
   clouder_label_info / clouder_artist_info
   vendor_track_map
   match_review_queue
        |
        v
   Triage / Curation     per-user overlays (ADR-0002)
   ─────────────
   triage_blocks / triage_buckets / triage_bucket_tracks
   categories / category_tracks
   playlists / playlist_tracks
   user_tags / track_tags
```

---

## Source layer

### ingest_runs

One row per Beatport API pull.

| Column | Type | Notes |
|---|---|---|
| run_id | String(36) PK | UUID |
| source | String(32) | `beatport` |
| style_id | Integer | Beatport genre ID |
| iso_year / iso_week | Integer nullable | Legacy ISO-week path |
| week_year / week_number | Integer nullable | Saturday-week path (ADR-0003) |
| period_start / period_end | Date nullable | Effective date window |
| is_custom_range | Boolean | True when caller overrides the derived window |
| raw_s3_key | Text | S3 key of `releases.json.gz` |
| status | String(32) | `RAW_SAVED` → `COMPLETED` \| `FAILED` |
| item_count / processed_count | Integer | Track counts |
| started_at / finished_at | TIMESTAMPTZ | |
| error_code / error_message | nullable | Set on failure |
| meta | JSONB | Freeform context captured at ingest time |

### source_entities

Raw payloads from any source, keyed by `(source, entity_type, external_id)`.

| Column | Type | Notes |
|---|---|---|
| source | String(32) | `beatport` or `spotify` |
| entity_type | String(32) | `track`, `artist`, `album`, `label`, `style` |
| external_id | String(64) | Source-specific ID |
| name / normalized_name | Text nullable | |
| payload | JSONB | Full source object |
| payload_hash | String(64) | SHA-256 of canonical JSON for change detection |
| first_seen_at / last_seen_at | TIMESTAMPTZ | |
| last_run_id | String(36) FK → ingest_runs | nullable for Spotify rows |

Index: `idx_source_entities_run` on `last_run_id`.

### source_relations

Entity-to-entity relationships in source terms. PK is the full 6-tuple.

| Column | Notes |
|---|---|
| source | |
| from_entity_type / from_external_id | |
| relation_type | `track_artist`, `track_album`, `album_label`, `track_style` |
| to_entity_type / to_external_id | |
| last_run_id | FK → ingest_runs |

---

## Canonical layer

```mermaid
erDiagram
    clouder_labels ||--o{ clouder_albums : "label_id"
    clouder_styles ||--o{ clouder_tracks : "style_id"
    clouder_albums ||--o{ clouder_tracks : "album_id"
    clouder_tracks ||--o{ clouder_track_artists : "track_id"
    clouder_artists ||--o{ clouder_track_artists : "artist_id"
```

### clouder_labels

| Column | Type | Notes |
|---|---|---|
| id | String(36) PK | |
| name / normalized_name | Text | `normalized_name` = lower + trim + collapsed whitespace |
| is_ai_suspected | Boolean default FALSE | Set by label enrichment (ADR-0008, ADR-0016) |
| ai_total / ai_checked / ai_tracks | Integer default 0 | AI reputation (migration 46): its tracks in CLOUDER, the ones `ai_lofcz` or `ai_deezer` checked (an `ok` row), the flagged ones. Recounted by `record_analysis_results` → `recount_ai_reputation` for the labels and artists of each results POST |
| ai_level | SmallInteger, generated | NULL without a flagged track; 1 = share of checked under 25%, 2 = 25–50%, 3 = over half. The SPA's monochrome AI badge; `ai_rep_sql` serves it as `{level, ai, checked, total}` |
| created_at / updated_at | TIMESTAMPTZ | |

### clouder_styles

Same shape as `clouder_labels` without `is_ai_suspected` and the `ai_*` columns, plus `is_hidden`
(Boolean default FALSE). An admin hides a style from the coverage matrix
popover (`PATCH /admin/styles/{style_id}`); hidden styles never come back
from `GET /styles`, but their tracks, runs and user selections are kept.

### clouder_artists

Same shape as `clouder_labels` including `is_ai_suspected` and the `ai_*` columns (an artist counts every track it is credited on, any role, once).

### clouder_albums

| Column | Type | Notes |
|---|---|---|
| id | String(36) PK | |
| title / normalized_title | Text | |
| release_date | Date nullable | From Beatport `publish_date` |
| label_id | String(36) nullable FK → clouder_labels | |
| release_type | String(16) nullable | `album` \| `single` \| `compilation`. Beatport does not expose this; populated from Spotify `album.album_type` during ISRC enrichment, then propagated from `clouder_tracks` via `propagate_release_type_to_albums` (ADR-0007). NULL until at least one track in the album has a successful Spotify lookup. |
| created_at / updated_at | TIMESTAMPTZ | |

Index: `idx_album_match (normalized_title, release_date, label_id)`. Canonicalization resolves albums through `identity_map`, not this index.

### clouder_tracks

| Column | Type | Notes |
|---|---|---|
| id | String(36) PK | |
| title / normalized_title | Text | |
| mix_name | Text nullable | e.g. `"Extended Mix"` |
| isrc | String(64) nullable | Partial index `idx_tracks_isrc WHERE isrc IS NOT NULL` |
| bpm / length_ms | Integer nullable | |
| publish_date | Date nullable | From Beatport |
| album_id | String(36) nullable FK → clouder_albums | |
| style_id | String(36) nullable FK → clouder_styles | |
| spotify_id | String(64) nullable | Partial index `idx_tracks_spotify_id WHERE spotify_id IS NOT NULL` |
| spotify_searched_at | TIMESTAMPTZ nullable | NULL = not yet searched; NOT NULL + spotify_id NULL = searched, not found |
| spotify_release_date | Date nullable | From `album.release_date` adjusted by `release_date_precision`. Partial index. Used by triage block classification: NULL→UNCLASSIFIED, before date_from→OLD, compilation→NOT, else→NEW |
| release_type | String(16) nullable | Mirror of parent album's `release_type` (ADR-0007) |
| is_ai_suspected | Boolean default FALSE | Dead: no writer, always FALSE; no API returns it. Kept only for the catalog export / `dim_track_history` |
| origin | Text default `'beatport'` | `beatport` \| `spotify_user_import` |
| created_at / updated_at | TIMESTAMPTZ | |

### clouder_track_artists

Junction table. PK is `(track_id, artist_id, role)`.

| Column | Notes |
|---|---|
| track_id FK → clouder_tracks | |
| artist_id FK → clouder_artists | |
| role | String(32) default `'main'` |

---

## Identity map

`identity_map` is the translation table between any external entity and its canonical CLOUDER counterpart.

PK: `(source, entity_type, external_id)`.

| Column | Type | Notes |
|---|---|---|
| source | String(32) | `beatport`, `spotify` |
| entity_type | String(32) | Source-side entity type |
| external_id | String(64) | Source ID |
| clouder_entity_type | String(32) | Canonical type |
| clouder_id | String(36) | UUID of canonical row |
| match_type | String(32) | `auto_create` (confidence=0.600), `isrc_match` (confidence=1.000) |
| confidence | Numeric(4,3) | |
| first_seen_at / last_seen_at | TIMESTAMPTZ | |

Index: `idx_identity_map_clouder (clouder_entity_type, clouder_id)` — reverse lookup.

**Write path**: `Canonicalizer` claims identities with `claim_identities` (`ON CONFLICT DO NOTHING`), reads the winners back, and creates canonical rows only for ids it won (ADR-0022). Claims and canonical rows share one `repository.transaction()` block, so they commit or roll back together.

**Read path**: `find_identities(source, entity_type, external_ids, transaction_id=)` — the `transaction_id` parameter is mandatory when called inside an active `repository.transaction()` block. Omitting it means the read issues against a separate Data API connection and misses in-flight writes: the identities just claimed do not resolve and the canonicalizer raises (the phase rolls back). See `src/collector/canonicalize.py` and `docs/backend/data-api.md`.

---

## Triage and curation overlays

All triage and curation tables are per-user. The canonical layer is shared; overlays are user-scoped.

```mermaid
erDiagram
    users ||--o{ triage_blocks : "user_id"
    triage_blocks ||--o{ triage_buckets : "triage_block_id"
    triage_buckets ||--o{ triage_bucket_tracks : "triage_bucket_id"
    clouder_tracks ||--o{ triage_bucket_tracks : "track_id"
    users ||--o{ categories : "user_id"
    categories ||--o{ category_tracks : "category_id"
    clouder_tracks ||--o{ category_tracks : "track_id"
    users ||--o{ playlists : "user_id"
    playlists ||--o{ playlist_tracks : "playlist_id"
    clouder_tracks ||--o{ playlist_tracks : "track_id"
```

### triage_blocks

One triage session per `(user_id, style_id, date window)`. State machine: `IN_PROGRESS → FINALIZED` (no re-open). Soft-deleted via `deleted_at`.

### triage_buckets

Each block has five fixed-type buckets (`NEW`, `OLD`, `NOT`, `DISCARD`, `UNCLASSIFIED`) plus N `STAGING` buckets — one per live category in the style at creation time. A `STAGING` bucket must have a non-null `category_id`; the coupling check is enforced at DB level.

`inactive=true` is set when the linked category is soft-deleted. `ON DELETE RESTRICT` on the `category_id` FK prevents silent nulling (which would break the check constraint).

### triage_bucket_tracks

PK `(triage_bucket_id, track_id)`. `ON CONFLICT DO NOTHING` makes moves idempotent at the call site.

**AI rule (2026-10-23).** A track that `ai_lofcz` or `ai_deezer` flags (any badge level) goes to `DISCARD`. A weak Deezer-only flag counts too: sparing those under 0.6 was tried and rolled back after listening showed them AI (migrations 54 and 55, 2026-12-20…24). It is the block option `triage_blocks.ai_to_discard`: on by default, a visible switch in the create dialog like the disliked labels / artists ones (migration 44; existing blocks kept it on).
- `create_block` classifies it there first, before likes and dates.
- A flagged result from the analyzer (`record_analysis_results` → `discard_ai_tracks`) moves it to `DISCARD` in every open block that keeps the option, from any bucket (`STAGING` too).
- A flagged track kept in a category leaves the category for the `DISCARD` bucket of its `source_triage_block_id` block, unless that block opted out (nowhere when it was added by hand). That user's tags on it go with the membership.
- Finalized blocks and playlists are not touched.

**AI labels / artists → NOT (migration 46).** `triage_blocks.ai_labels_min_level` / `ai_artists_min_level` (1–3, NULL = off, the create dialog's "From level N" selects, default off): at creation a track whose label, or any of whose artists, has `ai_level` ≥ that level goes to `NOT`, in the dislikes' tier (after the AI → `DISCARD` rule and likes → `FAV`). Only at creation; a later level change moves nothing. SQL fragments: `curation/triage_classify.py`.
- Migration 43 applied the rule once to the existing rows.

### categories

Permanent per-`(user_id, style_id)` track libraries. Soft-deleted via `deleted_at`. `position` is user-controlled. Unique constraint on `(user_id, style_id, normalized_name) WHERE deleted_at IS NULL`.

### category_tracks

PK `(category_id, track_id)`. `source_triage_block_id` is set when the track was promoted from triage finalize; null for direct adds.

### playlists / playlist_tracks

`playlists`: per-user named playlists, optionally synced to Spotify (`spotify_playlist_id`). Status: `active` | `completed`. Soft-deleted.

`playlist_tracks`: ordered membership. `position` has a deferrable unique constraint on `(playlist_id, position)` to allow bulk reorder within a transaction.

### public_pages / playlist_episodes

The public page ([ADR-0033](../adr/0033-static-public-page.md), migration 56). `public_pages`: one row for the whole installation (`uq_public_pages_singleton`), the page's `settings` as JSON (tagline, portrait, social links, up to three masters with their texts), plus the digest and time of the last publish. `playlist_episodes`: marks a playlist as a numbered episode (`number` unique per user, date, titles in two languages, `youtube_video_id`); goes away with its playlist.

`public_page_similar` / `public_page_lines` (migration 57) feed "About the track" in the page's player. `public_page_similar`: up to five similar-sounding tracks per episode track, in order. `public_page_lines`: per user and artist or label, the Russian text of its description, the English text it was translated from, and whether the owner edited or hid it. A background job fills both ([ADR-0033](../adr/0033-static-public-page.md)).

### Vendor match tables

`vendor_track_map` — PK `(clouder_track_id, vendor)`. One row per track per vendor. Idempotent upsert. `match_type`: `isrc`, `fuzzy`, `manual`. See `search-and-enrichment.md`.

`match_review_queue` — low-confidence candidates awaiting manual approval. Partial unique index `uq_review_pending (clouder_track_id, vendor) WHERE status='pending'` prevents duplicate pending entries.

### Audio analysis tables

| Table | Key | Notes |
|---|---|---|
| `track_analyses` | `(track_id, analyzer)` | One row per track and analyzer. Status is `leased` (with `lease_id` / `leased_until`, 30 min), `ok`, `failed` (final) or `unusable_source`. Also holds `version`, `result jsonb`, `audio_sha256`, `video_id` and `analyzed_at`. The partial index `ix_track_analyses_ai_flag` on `(track_id, analyzer)` over ok AI-flagged rows serves the `ai_verdict` level in the track lists (`ai_lofcz` + `ai_deezer`: both → `high`, lofcz only → `medium`, deezer only → `low`; migration 40; it replaced the lofcz-only index). Cascades on track delete. |
| `analysis_service_state` | `service` | The analyzer's heartbeat for the admin card: `last_claim_at`, `last_result_at`, and `claim_analyzers` (the names it asked for). |

**Claim order (2026-10-23).** `claim_analysis` hands out the tracks waiting in an open triage block first: any user, any bucket but `DISCARD`, because they are what the owner is about to triage. The rest of the catalog comes after them. Within each group the newest release goes first.

**Claim size (2026-11-29).** A claim takes up to 500 tracks, and a batch pass asks for its whole batch in a few calls. Every claim walks the catalog newest-first past the tracks already analyzed (~200k by late November), so its cost hardly depends on the limit. In November 120 claims of 20 per pass, ~460 a day, made ~25M Aurora read I/Os a day, most of the month's RDS bill.

**Claim indexes (migration 50, 2026-12-11).** The walk probed the `vendor_track_map` and `track_analyses` heaps (fat payload / result jsonb) for every skipped track, ~110k pages per cold claim. Past ~280k analyzed tracks a claim outran the gateway's 30 s, the analyzer retried 500–640 times a day, and Aurora read 40–127M I/Os a day for no results (2026-12-07..11). Covering indexes (`ix_clouder_tracks_by_release`, `ix_vendor_track_map_ytmusic`, and since migration 51 the `track_analyses` primary key itself, `INCLUDE (status, leased_until, lease_id)`) make every probe index-only, ~18k pages cold and ~0 warm. The `track_analyses` columns sit in the key, not in a twin index: for a one-row probe the planner rounds a partly visible table's heap fetches up to one page, so a twin costs the same as the plain key and loses the tie (seen on prod with migration 50's `ix_track_analyses_claim`). The walk was still linear in analyzed tracks.

**Pending flag (migration 52, 2026-12-12).** `clouder_tracks.analysis_pending` is true when a track has a ytmusic match and one of `analysis_pending_analyzers()` (`ai_deezer`, `ai_lofcz`, `light_profile`) has no final row; a lease, live or expired, is not final. Row triggers on `track_analyses` (lease-only writes skipped) and `vendor_track_map` keep it in step with every writer. The partial index `ix_clouder_tracks_analysis_pending` (release order, `INCLUDE (length_ms)`, `WHERE analysis_pending`) holds only waiting tracks, so a claim for analyzers within `PENDING_ANALYZERS` (`collector/schemas.py`) reads O(limit) entries: locally at prod scale ~4.6M → ~28k buffers, 3 s → 30 ms. Any other analyzer falls back to the full walk. Adding an analyzer to the set = a migration that replaces the SQL function and reruns the recount, plus the Python set (`tests/db/test_analysis_pending_pg.py` checks they match).

**Admin status (2026-12-11).** `GET /admin/analysis/status` counts `due` as matched minus held in one join, and reads the pair's AI flags through the `ix_track_analyses_ai_flag` partial index instead of every result jsonb. On prod the two took 2.5 s and 3.4 s of the endpoint's ~7.6 s warm; at prod scale locally they went 1.27 → 0.37 s and 1.26 → 0.61 s.

### Triage suggestions tables (migration 45)

| Table | Key | Notes |
|---|---|---|
| `audio_features` | `video_id` | Marks a video whose `light-1` profile (16 778 float16, `features/light-1/<video_id>.f16` in S3) exists. `version`, `audio_sha256`, `created_at`. |
| `audio_waveforms` | `video_id` | The player's waveform of a video (migration 48), posted by the analyzer for every video it analyzes; `POST /v1/analysis/waveforms` also marks the video's tracks `waveform ok` in `track_analyses` (a re-match moves the row like `light_profile`), so tracks without one can be claimed later. `data` is base64 of `wave-1`: 3 bands (20–250 Hz, 250 Hz–4 kHz, 4–16 kHz) × 600 time bins of u8 dB against the band's loudest bin (0 = 36 dB below). `duration_ms` is the decoded length: `GET /tracks/{track_id}/waveform` returns the waveform only when the Spotify track's `duration_ms` is within 3 s of it. `version`, `audio_sha256`, `created_at`. |
| `ml_models` | `(user_id, style_id)` | One model per user and style. `version = 0` means requested, never trained. Also `trained_at`, `retrain_requested_at`, `n_labels`, `n_keep`, `keep_threshold`, `classes jsonb`, `metrics jsonb`, `artifact_key`. Cascades on user delete. |
| `track_predictions` | `(user_id, style_id, track_id)` | Scores of the current model: `model_version`, `keep_score`, `keep`, `categories jsonb`, `scored_at`. Cascades on user and track delete. |

### User tag tables

`user_tags`: per-user custom tags (name, optional color).
`track_tags`: PK `(user_id, track_id, tag_id)`.

---

## Multi-tenant overlay model

CLOUDER uses a shared canonical core with per-user overlay tables. See ADR-0002 for the full rationale.

- `clouder_*` tables are shared across all users. No user FK on canonical rows.
- `triage_blocks`, `categories`, `playlists`, `user_tags` are per-user. Every row carries `user_id`.
- `category_tracks`, `triage_bucket_tracks`, `playlist_tracks` are user-scoped through their parent table.
- One PostgreSQL database (`clouder`). Row-level access control is enforced in the application layer (handler + repository queries filter by `user_id` from JWT context).
