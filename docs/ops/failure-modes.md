# Failure modes, RPO and RTO

What breaks, how we find out, what the user sees, and how to recover. Every alarm emails the owner through one SNS topic. Alarm names carry the `clouder-prod-` prefix; `<fn>` is a Lambda name (`clouder-prod-curation`, …). RPO is how much data can be lost; RTO is how long until the function works again.

## Failure modes

| Failure | Detection | Impact | Recovery | RPO / RTO |
|---|---|---|---|---|
| **PostgreSQL connections exhausted** (each warm container holds its own connections; no pooler) | `clouder-prod-postgres-connections-high` (above 120 of about 180) | New connections fail: API 500s, workers retry through SQS | Lower the busy worker's concurrency; idle connections close after 300 s ([runbook](runbook.md#postgresql-alarms)) | 0 / minutes |
| **PostgreSQL CPU or burst credits exhausted** (burstable `db.t4g.small`) | `clouder-prod-postgres-cpu-high` (above 60 % for 30 minutes), `clouder-prod-postgres-cpu-credits-low` (below 50) | Slow queries; API 503 at 29 s, statements cancelled at 45 s | Fix the heavy query, or move to a larger instance class ([runbook](runbook.md#postgresql-alarms)) | 0 / one deploy |
| **PostgreSQL storage full** | `clouder-prod-postgres-storage-low` (below 3 GB free) | Writes fail once the volume is full | Autoscaling grows it to 100 GB; past that, raise `max_allocated_storage` ([runbook](runbook.md#postgresql-alarms)) | 0 / one deploy |
| **PostgreSQL data lost or corrupted** (bad migration, bad delete) | Data-quality checks (`clouder-prod-data-quality-failed-checks`), user reports | Wrong or missing curation data | Point-in-time restore to a new instance, repoint Terraform ([postgres.md](postgres.md#data-protection)) | about 5 minutes / not measured on RDS: the restore, the repoint and a deploy |
| **Beatport login or API down** | `clouder-prod-auto-ingest-failed`, `<fn>-errors` on `auto-ingest` | No new weeks ingested; the catalog lags | Automatic: the due weeks stay due and the next run (3 a day) picks them up. Credentials: [runbook](runbook.md#auto-ingest-run-failed) | 0 (Beatport is the source) / the next scheduled run |
| **Spotify bans the app (429, long Retry-After)** | `spotify_search_paused` in the worker log; tracks without a Spotify link | Spotify links arrive after the ban (hours) | Automatic: the ban is stored in `vendor_rate_limits` and one delayed resume message restarts the search after it ([runbook](runbook.md#spotify-search-paused-rate-limit-ban)) | 0 / the ban's length |
| **Spotify, YouTube or an LLM vendor down or rate-limited** | `<fn>-errors` on the worker; DLQ `…-dlq-has-messages` after the retries | Enrichment, matching or comments arrive late; publishing returns an error to the user, who retries | SQS redelivers after the visibility timeout; then redrive the DLQ ([runbook](runbook.md#dlq-messages)) | 0 while the message is in the DLQ (14 days; 4 for the enrichers, 1 for auto-enrich dispatch) / redrive |
| **An enrichment vendor is out of credit** (Tavily, DeepSeek: 402; OpenAI: `insufficient_quota`) | `clouder-prod-enrichment-out-of-credit` (any such error within an hour) | Label and artist enrichment lose that vendor; Instagram and social links stop being filled | Top up the vendor account ([runbook](runbook.md#enrichment-vendor-out-of-credit)) | 0 / one top-up |
| **Analyzer stopped** (the PC off or offline, the container down) | `clouder-prod-analyzer-silent` (no accepted results for 12 h) | No new light profiles, waveforms, AI flags or suggestions; the unprofiled backlog grows | Restart it on the PC ([runbook](runbook.md#analyzer-silent)); expired leases go back to the next claim | 0 (the tracks are analyzed again) / one restart |
| **DLQ growth** (a poison message, a code bug) | `…-dlq-has-messages` (any message) | That work item is stuck | Read the message, fix, redrive ([runbook](runbook.md#dlq-messages)) | 0 / one fix |
| **Firehose cannot deliver telemetry** | `clouder-prod-telemetry-delivery-freshness` (records older than 15 min) | Home analytics cards go stale | Fix the permission or schema; Firehose retries for 24 h ([runbook](runbook.md#telemetry-delivery-stalled)) | 0 within 24 h, events beyond that are lost / one fix |
| **dbt build or Athena fails** | `clouder-prod-transform-failed` | Silver/gold stop advancing; the cards stay correct for two missed nights because they read the last three days from bronze | Read the CodeBuild log, fix, re-run ([runbook](runbook.md#nightly-dbt-build-failed)) | 0 (rebuilt from bronze) / one build |
| **Catalog export fails or times out** | `clouder-prod-catalog-export-errors`, then `clouder-prod-transform-failed` (`dbt source freshness` finds no complete snapshot for today) | Silver/gold still advance on yesterday's track → style map; per-style cards lose style names after three failed nights | Fix, re-run the export and the transform ([runbook](runbook.md#stale-catalog-export)) | 0 (PostgreSQL is the source) / one export + one build |
| **Raw S3 object deleted or overwritten** | Backfill or canonicalization errors on a missing key | That run cannot be replayed | Restore the previous version (the bucket is versioned), then replay ([backfill.md](backfill.md)) | 0 / restore + replay |
| **A bad deploy** | The deploy's smoke test; `<fn>-errors`, `<fn>-duration-p95` | Errors on the changed routes until the smoke step | API Lambdas: the deploy points their `live` aliases back to the previous versions automatically ([deploy.md](deploy.md#rollback)). Frontend and workers: revert the PR. Migrations run first and are written to be backward compatible | 0 / minutes (API), one CI + deploy cycle (the rest) |
| **IAM regression** (a role lost a permission) | `<fn>-errors` with `AccessDenied` in the log | That function fails; SQS messages retry, then land in the DLQ | Fix `infra/lambda_roles.tf`, deploy, redrive. `tests/unit/test_iam_per_function_infra.py` guards the wiring | 0 / one deploy |
| **Upstream data drift** (Beatport changes a field) | `clouder-prod-contract-drift`, `clouder-prod-quarantined-records` | Bad records go to quarantine instead of the catalog | Update the contract, replay the affected runs ([runbook](runbook.md#contract-drift-or-quarantined-records), [contracts.md](../data/contracts.md)) | 0 (raw is kept) / fix + replay |
| **Data quality regression** (stale, missing or implausible data) | `clouder-prod-data-quality-failed-checks` (nightly, 00:10 UTC) | Depends on the check | [data-quality.md](../data/data-quality.md) | — |
| **API abuse or a traffic spike** | 429s in the access log ([runbook](runbook.md#429-too-many-requests-from-the-api)) | Excess requests get 429 | Stage throttling (100 rps, burst 200) holds; raise it in Terraform if legitimate | 0 / immediate |

## Data stores

| Store | Protection | RPO | RTO |
|---|---|---|---|
| PostgreSQL | Deletion protection, 7-day point-in-time restore, final snapshot on delete | ~5 minutes | Restore to a new instance and repoint Terraform (neither rehearsed on RDS; the Aurora restore took 16 min 46 s on 2026-10-11) |
| S3 raw (`releases.json.gz`, `meta.json`, covers) | Versioned, no force-destroy; old versions move to Glacier Instant Retrieval after 30 days and never expire | 0 | Minutes per object (instant retrieval), then a backfill replay |
| S3 lake bronze (telemetry, catalog snapshots) | Not versioned | Everything not yet in silver | Silver keeps the deduplicated history; the raw events themselves cannot be recovered |
| Iceberg silver / gold | Iceberg snapshots (Athena keeps 5 days after `VACUUM`); rebuildable from bronze | 0 while bronze exists | One `dbt build --full-refresh` |
| SSM parameters | GitHub secrets are the source; the deploy workflow writes them | 0 | Run the Deploy workflow |
| Terraform state | S3 backend outside this configuration | — | — |

## Known gaps

- **The lake bucket is not versioned and has `force_destroy = true`** (it was renamed once and its data was disposable then). Losing it loses the raw telemetry; silver keeps the history.
- **The PostgreSQL restore has not been rehearsed, and the repoint is not written.** The Aurora restore was (2026-10-11: RTO 16 min 46 s to a queryable copy, RPO 3 min 14 s, identical row counts — [game day](../postmortems/2026-10-11-game-day-aurora-restore.md)); on RDS, Terraform tracks the instance by its resource id, so making production use a restored copy means importing it and new `rds-db:connect` ARNs ([postgres.md](postgres.md#data-protection)).
- **Single-AZ, no standby.** RDS repairs a failed host in place (minutes of downtime); an AZ outage means a point-in-time restore to a new instance.
- **Short DLQ retention on the enrichers (4 days) and auto-enrich dispatch (1 day).** An outage noticed later than that loses those work items; label and artist runs can be started again from the admin enrichment pages.
- **Errors alarms treat missing data as not breaching**, so a function that is never invoked never alarms. Freshness checks (data quality, telemetry freshness, the auto-ingest run alarm) cover the scheduled paths.
