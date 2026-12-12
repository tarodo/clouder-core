# ADR-0032: RDS PostgreSQL with a direct driver (supersedes ADR-0001)
Status: Accepted
Date: 2026-12-12

## Context

ADR-0001 chose the RDS Data API because Aurora Serverless v2 paused at `min_acu=0` and psycopg
was hard to package. Neither still holds:

- psycopg[binary] ships in the Lambda zip.
- The workload (one user, ~5 GB) costs Aurora two to three times what a flat RDS
  `db.t4g.small` costs, because Aurora bills an ACU floor plus every I/O.

The Data API does not exist for RDS PostgreSQL.

## Decision

Production runs on RDS PostgreSQL 16 (`clouder-prod-postgres`, `db.t4g.small`, publicly
accessible, TLS required, IAM auth). Runtime code reaches it through
`src/collector/pg_client.py:PgClient`:

- It is a psycopg-based drop-in for `DataAPIClient`.
- It returns the Data API's value formats and binds parameters the same way.
- It gives each transaction its own connection.
- It connects as `clouder_app` with an IAM token.

`DB_BACKEND` (`data_api` | `postgres`) selects the client. The Lambdas stay outside the VPC, so
there is no NAT and there are no endpoints; the security group cannot pin a source range.

## Consequences

- psycopg is allowed in `src/collector/`, but only through `PgClient` (plus Alembic and the
  clone in the migration Lambda). Repository code keeps using the `DataAPIClient` interface.
- No cold-start 503 (ADR-0014 no longer applies on RDS). There is no per-I/O bill.
- Per-call overhead drops from ~20–50 ms (HTTPS) to ~1 ms. A cold container pays one TLS plus
  IAM connect.
- Kept from the Data API:
  - The 45 s statement timeout (`statement_timeout`).
  - The 3 min idle-transaction expiry.
  - `transaction_id` visibility: without it, a call runs on another connection.
- New failure modes: connection exhaustion (alarm at 120 of ~180), CPU credits on a burstable
  instance (alarms), and a public endpoint (TLS, IAM, and a 7-day rotating master password).
- Aurora stays, paused, for rollback until the owner deletes it. The Data API path goes with it.

Design and cutover: `docs/superpowers/specs/2026-12-12-rds-migration-design.md`.
