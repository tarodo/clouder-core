# Aurora Serverless v2 → RDS PostgreSQL db.t4g.small

Date: 2026-12-12 · Status: in progress · ADR: [0032](../../adr/0032-rds-postgres-direct-driver.md)

## Why

One user, ~5 GB of data, yet Aurora bills $65–85/month after the claim fix (#458): ACU floor plus
I/O on every page read. RDS `db.t4g.small` (2 vCPU burst, 2 GiB) with 20 GB gp3 costs a flat
~$29/month (instance $23.4, storage $2.3, public IPv4 $3.6), with no per-I/O charge and no
cold-start 503 (ADR-0014).

Measured 2026-12-12: 50 tables, 5.07 GB with indexes (heap ~3.5 GB; `source_entities` 1.6 GB is
the largest), PostgreSQL 16.13, region us-east-1.

## What changes

The RDS Data API exists only for Aurora, so runtime code needs a direct driver. `psycopg[binary]`
already ships in the Lambda zip (the migration Lambda uses it).

### 1. `PgClient`: a drop-in for `DataAPIClient`

`src/collector/pg_client.py`. Same methods (`execute`, `batch_execute`, `begin_transaction`,
`commit_transaction`, `rollback_transaction`, `transaction()`), same results. It subclasses
`DataAPIClient` so the ~35 annotated call sites and mypy stay untouched.

- **Results look exactly like the Data API's** (probed on prod 2026-12-12), because callers parse
  strings:
  - timestamptz / timestamp: `YYYY-MM-DD HH:MM:SS[.fff|.ffffff]` in UTC with no offset. A zero
    fraction is dropped; up to 3 digits are padded to 3, more to 6.
  - date: `YYYY-MM-DD`. time: same fraction rule.
  - numeric: the server's text (`"1.50"`).
  - json / jsonb: a string.
  - uuid: a string.
  - int, float, bool, bytea: native.
  - Arrays: lists of the same element forms.
  - NULL: `None`.
  
  Implemented as text loaders registered for those type OIDs, so arrays follow automatically.
- **Parameters work like Data API parameters** (the same rules as `tests/db/pg_data_api.py`):
  - `:name` placeholders.
  - str is sent as `varchar`, int as `int8`, dict/list as `json`.
  - An aware datetime becomes naive UTC (Data API `typeHint=TIMESTAMP`).
- **Connections:**
  - One autocommit connection for calls without a `transaction_id`.
  - Each transaction gets its own connection from a small idle pool, using an explicit
    `BEGIN`/`COMMIT`/`ROLLBACK`.
  - A module-level singleton per container, created by the factory.
  - A broken idle connection (killed by `idle_session_timeout` or the network) is replaced, and
    the autocommit statement or `BEGIN` is retried once. A statement inside a transaction is
    never retried.
- **Session settings, mirroring the Data API:**
  - `TimeZone=UTC`.
  - `statement_timeout=45s` (the Data API stops a call at 45 s).
  - `idle_in_transaction_session_timeout=180s` (Data API transactions expire after 3 min idle;
    this also frees the locks of a Lambda killed mid-transaction).
  - `idle_session_timeout=300s` (drops connections of frozen or dead containers).
  - `application_name=$AWS_LAMBDA_FUNCTION_NAME`.
- **Auth:** IAM tokens (`generate_db_auth_token`, signed locally, valid 15 min, used only at
  connect). There is no secret to fetch and nothing to rotate. TLS uses
  `sslmode=verify-full` with the RDS CA bundle shipped in the zip.
- **Factory:** `create_default_data_api_client(...)` returns the `PgClient` singleton when
  `DB_BACKEND=postgres`, and otherwise the `DataAPIClient` as today.

### 2. Env contract

All DB Lambdas get:

| var | value |
|---|---|
| `DB_BACKEND` | `data_api` (default) \| `postgres` — `var.db_backend` |
| `DB_HOST` | `aws_db_instance.postgres.address` |
| `DB_PORT` | `5432` |
| `DB_NAME` | `clouder` |
| `DB_USER` | `clouder_app` |

`AURORA_*` stays while Aurora exists: the call-site gates read it.

The migration Lambda gets `DB_BACKEND`, `DB_HOST`, `DB_PORT` and `DB_NAME`, and connects as
`AURORA_DB_USER` (`clouder_migrator`) through IAM on either backend.

### 3. Infra (`infra/`)

- **Network:**
  - An IGW.
  - Two public subnets (new CIDRs, the same AZs as `db_a`/`db_b`).
  - A route table with `0.0.0.0/0 → IGW`.
  - A DB subnet group `postgres`.
  - An SG `postgres` that allows 5432 from `0.0.0.0/0`. The Lambdas sit outside the VPC, so no
    source range exists to pin; access is protected by TLS plus IAM / a managed password.
  - The migration Lambda (private subnets) reaches the instance's private IP through VPC DNS.
- **`aws_db_instance.postgres`:**
  - `clouder-prod-postgres`, postgres 16.13, `db.t4g.small`.
  - gp3 20 GB with autoscaling to 100 GB, encrypted.
  - `publicly_accessible`, IAM auth, managed master `clouder_admin`.
  - The default parameter group (PG16 already sets `rds.force_ssl=1`).
  - Backups 7 days, deletion protection, a final snapshot, auto minor upgrades
    (`ignore_changes = [engine_version]`), no Multi-AZ.
- **IAM:** every DB Lambda role gets `rds-db:connect` on `dbuser:<resource_id>/clouder_app`. The
  migration role gets it on `/clouder_migrator`.
- **Alarms:** CPU > 60 % for 30 min, `CPUCreditBalance` < 50, `FreeStorageSpace` < 3 GB,
  `DatabaseConnections` > 120.

### 4. Roles on RDS (bootstrap, as master over the public endpoint)

```sql
CREATE ROLE clouder_migrator LOGIN;            GRANT rds_iam TO clouder_migrator;
GRANT CREATE, CONNECT, TEMP ON DATABASE clouder TO clouder_migrator;
GRANT ALL ON SCHEMA public TO clouder_migrator;
CREATE EXTENSION IF NOT EXISTS vector;          -- the migration's IF NOT EXISTS is then a no-op
CREATE ROLE clouder_app LOGIN IN ROLE clouder_migrator;  GRANT rds_iam TO clouder_app;
GRANT rds_superuser TO clouder_migrator;       -- clone only (session_replication_role); revoked after
```

`clouder_app` inherits the owner's rights: the same reach the runtime had as `clouder_admin`
through the Data API, minus `rds_superuser`. `clouder_agent_ro` is recreated with
`scripts/create_agent_reader.py`.

### 5. Clone (actions of the migration Lambda, inside the VPC)

The source is Aurora and the target is RDS, both as `clouder_migrator` through IAM. Every clone
action refuses to run when `DB_BACKEND=postgres`, because RDS is live by then.

1. **`clone_prepare`:**
   - Run `alembic upgrade head` on the target.
   - Check that source and target `alembic_version` match.
   - `TRUNCATE` every target table except `alembic_version`.
   - Return the tables, biggest first.
2. **`clone_table {table}`:**
   - Target session: `session_replication_role=replica`, which skips triggers (such as
     `analysis_pending`) and FK checks; the copied data is already consistent.
   - `TRUNCATE` the table.
   - Stream `COPY (SELECT cols …) TO STDOUT` into `COPY t (cols) FROM STDIN`. `cols` is the
     target's non-generated columns.
   - Commit.
3. **`clone_finish`:**
   - `setval` every sequence from the source.
   - `ANALYZE`.
   - Compare exact `count(*)` per table on both sides.
   - Return the mismatches.

A local driver, `scripts/rds_cutover.py`, invokes these actions with `read_timeout=910` and no
retries (the #459 lesson).

### 6. Cutover

1. PR 1 (dual path, `db_backend=data_api`) merged and deployed. RDS exists and is empty.
2. `rds_cutover.py bootstrap`.
3. `freeze`: reserved concurrency 0 on every `clouder-prod-*` function except the migration one,
   and all SQS event source mappings disabled. The previous state goes to a file. EventBridge
   async invokes queue up and retry after the unfreeze.
4. `clone`: prepare, then every table, then finish. Every count must match.
5. Merge flip PR 2 (`db_backend = "postgres"` plus the docs).
   - The deploy's migration phase runs alembic on RDS (a no-op).
   - The full apply flips every Lambda and restores the concurrency and ESMs Terraform manages.
6. `unfreeze` (restores the recorded state), then smoke tests: Home, triage, an analyzer claim,
   and the logs.
7. Revoke `rds_superuser` from `clouder_migrator` and recreate `clouder_agent_ro`.

**Rollback:** revert PR 2. Aurora stays (auto-paused, storage only, ~$0.5/month) and loses
whatever RDS took in since the cutover. Deleting Aurora and the Data API path is a later PR,
after the owner's OK.

## Out of scope

Deleting Aurora; removing `DataAPIClient` and the `AURORA_*` gates; a PgBouncer or RDS Proxy
(the connection count is fine: ~180 max versus a handful of warm containers).
