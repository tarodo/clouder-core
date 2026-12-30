# Architecture Decision Records

ADRs capture the *why* behind load-bearing architectural choices in CLOUDER. They are short (≤ 2 pages), append-only, and stable: once accepted, an ADR is not edited — a new ADR supersedes it.

## Status flow

`Proposed` → `Accepted` → `Superseded by ADR-NNNN` (or `Deprecated`).

## Numbering

Four-digit, monotonic, never reused. The next free number is `0033`.

## Template

```markdown
# ADR-NNNN: <Short title>
Status: Accepted
Date: YYYY-MM-DD

## Context
What problem, what forces, what alternatives were considered.

## Decision
What we chose.

## Consequences
Trade-offs accepted. What becomes harder. Cross-references to topical docs.
```

## Index

| #    | Title                                                                                   |
|------|-----------------------------------------------------------------------------------------|
| 0001 | [RDS Data API at Lambda runtime (vs psycopg)](0001-data-api-runtime.md)                 |
| 0002 | [Multi-tenant overlay model](0002-multi-tenant-overlay.md)                              |
| 0003 | [Saturday-week as canonical period](0003-saturday-week.md)                              |
| 0004 | [Provider abstraction with `VENDORS_ENABLED` gate](0004-provider-abstraction.md)        |
| 0005 | [RDS IAM auth for migration Lambda](0005-iam-auth-migration.md)                         |
| 0006 | [Spotify metadata fallback with strict / relaxed tiers](0006-spotify-metadata-fallback.md) |
| 0007 | [`release_type` derived from Spotify, propagated to canonical](0007-release-type-propagation.md) |
| 0008 | [`is_ai_suspected` soft propagated flag](0008-ai-suspected-flag.md)                     |
| 0009 | [Frontend stack — React 19 + Mantine 9](0009-frontend-stack.md)                         |
| 0010 | [Tap-to-assign curation UX](0010-tap-to-assign.md)                                      |
| 0011 | [Spotify token bundled with CLOUDER auth refresh](0011-spotify-token-bundling.md)       |
| 0012 | [Optimistic shrink, reducer ADVANCE no-op](0012-optimistic-shrink.md)                   |
| 0013 | [PlaybackProvider in authenticated layout, SDK lazy-loaded](0013-playback-lazy-load.md) |
| 0014 | [Aurora Serverless v2 `min_acu=0`](0014-aurora-min-acu-zero.md)                         |
| 0015 | [Refresh-cookie replay = revoke all sessions](0015-refresh-cookie-replay.md)            |
| 0016 | [Label enrichment subsystem (multi-vendor consensus, async)](0016-label-enrichment.md) |
| 0017 | [Artist enrichment mirrors label enrichment](0017-artist-enrichment.md)                  |
| 0018 | [Triage bucket auditioning + create-time classification](0018-triage-buckets.md)         |
| 0019 | [YouTube Music as a second vendor (match + publish)](0019-youtube-music-vendor.md)       |
| 0020 | [Canonical top-level artist/label routes](0020-canonical-entity-routes.md)               |
| 0021 | [Spotify playlist import as a synchronous mirror playlist](0021-spotify-playlist-mirror-import.md) |
| 0022 | [Set-based, claim-then-read canonicalization](0022-set-based-canonicalization.md) |
| 0023 | [Data-quality checks as plain SQL in a scheduled Lambda](0023-sql-data-quality-checks.md) |
| 0024 | [Replayable canonicalization and a Step Functions backfill](0024-replayable-canonicalization-backfill.md) |
| 0025 | [Iceberg silver/gold built by dbt on Athena](0025-iceberg-dbt-lakehouse.md) |
| 0026 | [Raw Beatport data contract as data, with quarantine and drift alarms](0026-raw-data-contract.md) |
| 0027 | [Auto-ingest with a per-run Beatport login and EventBridge Scheduler](0027-auto-ingest.md) |
| 0028 | [A read-only plan role for pull requests, an environment-gated deploy role](0028-ci-roles.md) |
| 0029 | [API Lambdas behind a live alias, a smoke test, and automatic rollback](0029-api-aliases-smoke-rollback.md) |
| 0030 | [The analyzer is a black box behind its contract](0030-analyzer-black-box.md) |
| 0031 | [One play rule in two engines, pinned by a shared contract test](0031-play-rule-contract.md) |
| 0032 | [RDS PostgreSQL with a direct driver (supersedes ADR-0001)](0032-rds-postgres-direct-driver.md) |
| 0033 | [The public page is static files built by a button](0033-static-public-page.md) |
