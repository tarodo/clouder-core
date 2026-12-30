# Environment Variables Reference

All Lambda functions are deployed and configured by Terraform (`infra/lambda.tf`). Values that are sensitive credentials are stored in SSM Parameter Store (SecureString) and referenced by parameter name; the Lambda reads them at cold start via the AWS SDK.

Secrets are cached per container via `lru_cache` in `src/collector/settings.py`. Rotated credentials require a Lambda cold start (deploy new version or update function configuration) to take effect.

---

## API and worker Lambda (`clouder-prod-collector-api`)

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `RAW_BUCKET_NAME` | string | — | S3 bucket for raw Beatport snapshots (`infra/s3.tf`) |
| `RAW_PREFIX` | string | `raw/bp/releases` | S3 key prefix for raw payloads |
| `BEATPORT_API_BASE_URL` | string | `https://api.beatport.com/v4/catalog` | Beatport API base URL |
| `CANONICALIZATION_ENABLED` | bool | `false` | Set `true` in prod to enqueue canonicalization after ingest |
| `CANONICALIZATION_QUEUE_URL` | string | — | SQS queue URL for canonicalization tasks |
| `DB_BACKEND`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` | — | — | Database connection ([below](#database-connection-every-db-lambda)) |
| `AURORA_CLUSTER_ARN` | string | — | Aurora cluster ARN for RDS Data API calls (`DB_BACKEND=data_api`); with `postgres` only the call-site gate |
| `AURORA_SECRET_ARN` | string | — | Secrets Manager ARN (`rds!cluster-...`) for Data API auth; gate as above |
| `AURORA_DATABASE` | string | `clouder` | Database name passed to Data API `ExecuteStatement`; gate as above |
| `LOG_LEVEL` | string | `INFO` | structlog minimum level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

Also applies to: `clouder-prod-canonicalization-worker`, `clouder-prod-backfill`, `clouder-prod-curation` (shared database / SQS vars only).

`clouder-prod-curation` also has the public page's own (`infra/curation.tf`, [ADR-0033](../adr/0033-static-public-page.md)); while the bucket is unset the page's preview and update answer "not set up":

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `PUBLIC_PAGE_BUCKET` | string | — | Bucket the page's files are written to |
| `PUBLIC_PAGE_DISTRIBUTION_ID` | string | — | CloudFront distribution to invalidate after an update |
| `PUBLIC_PAGE_URL` | string | — | The page's address, used in its links and link previews |

---

## Database connection (every DB Lambda)

`local.db_env` in `infra/postgres.tf`, merged into every Lambda that talks to the database ([ADR-0032](../adr/0032-rds-postgres-direct-driver.md)):

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `DB_BACKEND` | string | `data_api` | `postgres` selects `PgClient` on RDS PostgreSQL; `data_api` the Aurora Data API client. `var.db_backend`, set to `postgres` in `infra/prod.tfvars` |
| `DB_HOST` | string | — | `aws_db_instance.postgres.address` |
| `DB_PORT` | int | `5432` | Port |
| `DB_NAME` | string | — | `clouder` |
| `DB_USER` | string | — | `clouder_app` (`var.app_db_user`); `PgClient` signs an IAM token for it |

`PgClient` also reads `AWS_REGION` (for the token) and `AWS_LAMBDA_FUNCTION_NAME` (its `application_name`), both set by Lambda. The `AURORA_*` vars stay next to them while Aurora exists: the DB call sites still gate on them. See [`docs/ops/postgres.md`](postgres.md).

---

## `VENDORS_ENABLED`

Applies to any Lambda that uses `src/collector/providers/registry.py`. Comma-separated list of vendor names that the registry allows. Vendors not in this list raise `VendorDisabledError` from all registry accessors — their adapter code is never instantiated.

| Value | Status | Notes |
|-------|--------|-------|
| `beatport` | Active | Ingest adapter |
| `spotify` | Active | ISRC lookup + enrichment |
| `ytmusic` | Active | Metadata lookup for matching (the registry's exporter is a stub; publishing runs in curation) |
| `deezer` | Stub | Raises `VendorDisabledError` on use |
| `apple` | Stub | Raises `VendorDisabledError` on use |
| `tidal` | Stub | Raises `VendorDisabledError` on use |

Example: `VENDORS_ENABLED=beatport,spotify,ytmusic`

Adding a new vendor: create the adapter under `src/collector/providers/<vendor>/`, register a builder in `src/collector/providers/registry.py`, and add the name to `VENDORS_ENABLED`. See `docs/backend/providers.md` and ADR-0004.

---

## Spotify search worker (`clouder-prod-spotify-search-worker`)

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `SPOTIFY_CLIENT_ID` | string | — | **Direct** — highest precedence |
| `SPOTIFY_CLIENT_SECRET` | string | — | **Direct** — highest precedence; both must be set together |
| `SPOTIFY_CLIENT_ID_SSM_PARAMETER` | string | `/clouder/spotify/client_id` | SSM SecureString — used in prod; both SSM params must be set or the resolver falls through |
| `SPOTIFY_CLIENT_SECRET_SSM_PARAMETER` | string | `/clouder/spotify/client_secret` | SSM SecureString — see above |
| `SPOTIFY_CREDENTIALS_SECRET_ARN` | string | — | Legacy SM JSON `{"client_id": "...", "client_secret": "..."}` — lowest precedence |
| `SPOTIFY_METADATA_FALLBACK_ENABLED` | bool | `false` | Enable multi-stage fallback search when ISRC lookup returns 0 results |
| `SPOTIFY_FUZZY_TITLE_MIN` | float | `0.90` | Minimum title similarity for strict-tier acceptance (stage 2) |
| `SPOTIFY_FUZZY_ARTIST_MIN` | float | `0.85` | Minimum artist similarity for strict-tier acceptance (stage 2) |
| `SPOTIFY_FUZZY_DURATION_TOLERANCE_MS` | int | `3000` | Max duration delta (ms) for strict-tier acceptance; relaxed tier ignores this |
| `SPOTIFY_MIN_REQUEST_INTERVAL_MS` | int | `0` (Terraform: `650`) | Pause between Spotify API calls in one worker; the queue trigger runs at most `spotify_search_max_concurrency` (2) workers |
| `VENDORS_ENABLED` | string | — | Must include `spotify` |
| `AURORA_CLUSTER_ARN` | string | — | Aurora cluster ARN |
| `AURORA_SECRET_ARN` | string | — | Aurora master secret ARN |
| `AURORA_DATABASE` | string | `clouder` | Database name |

Credential resolution order: direct env (`SPOTIFY_CLIENT_ID` + `SPOTIFY_CLIENT_SECRET`) > SSM (both `*_SSM_PARAMETER` vars must be set) > `SPOTIFY_CREDENTIALS_SECRET_ARN`.

Fallback search stages (when `SPOTIFY_METADATA_FALLBACK_ENABLED=true`):

1. Sibling ISRCs (`±1`, `±2` on last digit) verified by title + artist similarity (no duration check).
2. Metadata search (`?q=track:<title> artist:<first_artist>`) with two acceptance tiers:
   - **Strict**: `title_sim >= SPOTIFY_FUZZY_TITLE_MIN`, `artist_sim >= SPOTIFY_FUZZY_ARTIST_MIN`, `|dur_diff| <= SPOTIFY_FUZZY_DURATION_TOLERANCE_MS`
   - **Relaxed**: `title_sim >= 0.95`, `artist_sim >= 0.95`, no duration check

See `docs/data/search-and-enrichment.md` and ADR-0006 for full fallback logic.

---

## Vendor match worker (`clouder-prod-vendor-match-worker`)

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `VENDORS_ENABLED` | string | — | Comma-separated; must include `spotify` for Spotify matching |
| `SPOTIFY_CLIENT_ID` | string | — | Same credential resolution as Spotify search worker (above) |
| `SPOTIFY_CLIENT_SECRET` | string | — | Same credential resolution as Spotify search worker (above) |
| `SPOTIFY_CLIENT_ID_SSM_PARAMETER` | string | — | SSM path |
| `SPOTIFY_CLIENT_SECRET_SSM_PARAMETER` | string | — | SSM path |
| `SPOTIFY_CREDENTIALS_SECRET_ARN` | string | — | Legacy SM ARN |
| `FUZZY_MATCH_THRESHOLD` | float | `0.92` | Minimum fuzzy score to cache a vendor match; scores below this go to `match_review_queue` |
| `FUZZY_DURATION_TOLERANCE_MS` | int | `3000` | Duration match window (ms) for the `duration_ok` scoring component |
| `AURORA_CLUSTER_ARN` | string | — | Aurora cluster ARN |
| `AURORA_SECRET_ARN` | string | — | Aurora master secret ARN |
| `AURORA_DATABASE` | string | `clouder` | Database name |

Note: `vendor_match_handler` upserts on cache hit (PK `(clouder_track_id, vendor)`); the operation is idempotent on retry.

---

## Auto-ingest Lambda (`clouder-prod-auto-ingest`)

Also carries `RAW_BUCKET_NAME`, `RAW_PREFIX`, `BEATPORT_API_BASE_URL`, `CANONICALIZATION_ENABLED`, `CANONICALIZATION_QUEUE_URL`, `DB_*`, `AURORA_*`, `VENDORS_ENABLED=beatport` and `LOG_LEVEL`, set as for the API Lambda (it runs the same ingest core).

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `BEATPORT_USERNAME_SSM_PARAMETER` | string | — | `/clouder/beatport/username` (SecureString, synced from GitHub by the deploy workflow) |
| `BEATPORT_PASSWORD_SSM_PARAMETER` | string | — | `/clouder/beatport/password` (same) |
| `BEATPORT_CLIENT_ID` | string | — | OAuth client id for the login flow, from GitHub secret `BEATPORT_CLIENT_ID` (`var.beatport_client_id`); empty = the login fails at step `client_id` |
| `AUTO_INGEST_SCHEDULE_GROUP` | string | — | EventBridge Scheduler group holding the `run-*` one-time schedules |
| `AUTO_INGEST_SCHEDULER_ROLE_ARN` | string | — | Role the one-time schedules use to invoke this function |

The API Lambda gets `AUTO_INGEST_FUNCTION_NAME` (`clouder-prod-auto-ingest`) to replan after a settings save and for "Run now". See [`docs/data/auto-ingest.md`](../data/auto-ingest.md).

---

## Migration Lambda (`clouder-prod-db-migration`)

| Name | Type | Default | Source / Purpose |
|------|------|---------|-----------------|
| `DB_BACKEND` | string | `data_api` | `postgres`: `upgrade` targets RDS and the `clone_*` actions are refused. `data_api`: `upgrade` targets Aurora |
| `DB_HOST` | string | — | RDS endpoint; required for the RDS target |
| `DB_PORT` | int | `5432` | RDS port |
| `DB_NAME` | string | `clouder` | RDS database name |
| `AURORA_WRITER_ENDPOINT` | string | — | Aurora writer endpoint (`upgrade` target under `data_api`, clone source) |
| `AURORA_PORT` | int | `5432` | Aurora port |
| `AURORA_DATABASE` | string | `clouder` | Aurora database name |
| `AURORA_AUTH_MODE` | string | `password` | Aurora only: `password` or `iam` — selects credential resolution path |
| `AURORA_SECRET_ARN` | string | — | Required when `AURORA_AUTH_MODE=password`; Secrets Manager ARN with `{username, password}` |
| `AURORA_DB_USER` | string | `clouder_migrator` | PostgreSQL role with `rds_iam`; the RDS login always, the Aurora login when `AURORA_AUTH_MODE=iam` |

The migration Lambda gets `local.db_endpoint_env` (no `DB_USER`). Connection details (see `src/collector/migration_handler.py`), all with `sslmode=require`:

- **RDS**: always IAM — `rds.generate_db_auth_token()` for `AURORA_DB_USER`, whatever `AURORA_AUTH_MODE` says.
- **Aurora, `password`** (legacy): reads `AURORA_SECRET_ARN` from Secrets Manager, extracts `username`/`password`, builds psycopg URL.
- **Aurora, `iam`** (prod): calls `rds.generate_db_auth_token()` for `AURORA_DB_USER`, builds psycopg URL with the token as password.

The role must have `rds_iam` granted by the master user; see [`docs/ops/postgres.md`](postgres.md#roles).
