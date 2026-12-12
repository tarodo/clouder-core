# PostgreSQL

Production runs on RDS PostgreSQL 16 ([ADR-0032](../adr/0032-rds-postgres-direct-driver.md), which supersedes ADR-0001), defined in `infra/postgres.tf`:

- Instance `clouder-prod-postgres`, `db.t4g.small` (2 vCPU burstable, 2 GiB), single-AZ. Database `clouder`.
- gp3 20 GB with storage autoscaling to 100 GB, encrypted.
- The default parameter group; PG16 already sets `rds.force_ssl=1`.
- AWS applies minor upgrades itself and Terraform ignores `engine_version` drift: on 2026-11-16 AWS moved Aurora from 16.11 to 16.13, and the pinned version then failed every deploy.

Runtime code reaches it through `PgClient` ([docs/backend/data-api.md](../backend/data-api.md)); `DB_BACKEND=postgres` (`var.db_backend` in `infra/prod.tfvars`) selects it.

---

## Network and TLS

- The runtime Lambdas run outside the VPC, so the instance is publicly accessible: security group `clouder-prod-postgres-sg` allows 5432 from `0.0.0.0/0`. There is no source range to pin; TLS and IAM auth protect it.
- It sits in two public subnets behind an internet gateway (`clouder-prod-postgres-subnets`).
- Clients connect with `sslmode=verify-full` and the RDS CA bundle in `src/collector/certs/rds-us-east-1-bundle.pem`.
- The migration Lambda runs in the private subnets and reaches the instance's private IP through VPC DNS.

Endpoint: `terraform output -raw postgres_address`, or

```bash
aws rds describe-db-instances --db-instance-identifier clouder-prod-postgres \
  --query 'DBInstances[0].Endpoint.Address' --output text
```

---

## Roles

| Role | Login | Use |
|---|---|---|
| `clouder_admin` | Master. RDS-managed secret (`rds!db-…`, `terraform output -raw postgres_master_secret_arn`), rotated every 7 days | Bootstrap and role creation only; no Lambda uses it |
| `clouder_migrator` | IAM | Owns the schema; the migration Lambda runs Alembic as it |
| `clouder_app` | IAM | Runtime Lambdas (`DB_USER`). Member of `clouder_migrator`, so it has the owner's table rights, without `rds_superuser` |
| `clouder_agent_ro` | Password in `clouder/agent/aurora-readonly` | Read-only, for a coding agent ([below](#read-only-role-for-an-agent)) |

Every DB Lambda role has `rds-db:connect` on `dbuser:<resource_id>/clouder_app`; the migration role has it on `/clouder_migrator` (`terraform output -raw postgres_resource_id`). An IAM token is signed locally, valid 15 minutes and used only at connect.

The roles, their `rds_iam` grants and the pgvector extension are not in Terraform. `scripts/rds_cutover.py bootstrap` creates them as the master user over the public endpoint. It also grants `rds_superuser` to `clouder_migrator`, which only the clone needed; `scripts/rds_cutover.py revoke-superuser` takes it back. Re-run both if the instance is ever rebuilt from scratch.

---

## Read-only role for an agent

`clouder_agent_ro` lets a coding agent read production without being able to change it:
- `SELECT` on every table, nothing else;
- `user_vendor_tokens`, `user_sessions` and `users.email` closed;
- read-only transactions by default and a 30 s statement timeout.

The migrator owns the tables but cannot create roles; the master user can create roles but owns no tables. So it takes two steps:

1. The master user creates the role: `PYTHONPATH=src .venv/bin/python scripts/create_agent_reader.py --rds`. It makes the role read-only and sets the password already stored in `clouder/agent/aurora-readonly`. Without `--rds` the script targets Aurora: it sets a new random password (sent as a SCRAM verifier, so the plaintext never reaches the database or its logs) and stores `{username, password}` in that secret.
2. Migration `20261021_41` grants the reads. On a fresh database, run step 1 first: if the role is missing, the migration stops the deploy and names the script.

Tables from later migrations become readable on their own. `tests/db/test_agent_reader_role_pg.py` fails on any readable column that looks like a token, password or email, so a new secrets table has to be closed in a migration.

Queries go over the public endpoint:

```bash
PGPASSWORD="$(aws secretsmanager get-secret-value --secret-id clouder/agent/aurora-readonly \
    --query SecretString --output text | jq -r .password)" \
  psql "host=<endpoint> dbname=clouder user=clouder_agent_ro sslmode=verify-full sslrootcert=src/collector/certs/rds-us-east-1-bundle.pem" \
  -c "SELECT count(*) FROM clouder_tracks"
```

---

## Monitoring

A burstable instance with no connection pooler (no RDS Proxy, no PgBouncer). Alarms in `infra/alarms.tf`, named `clouder-prod-postgres-<key>`, notify the shared SNS topic:

| Alarm | Fires when | Meaning |
|---|---|---|
| `cpu-high` | `CPUUtilization` > 60 % for 30 min | Sustained load drains the burst credits |
| `cpu-credits-low` | `CPUCreditBalance` < 50 | Close to running at the baseline |
| `storage-low` | `FreeStorageSpace` < 3 GB | Autoscaling should grow the volume first; check it did |
| `connections-high` | `DatabaseConnections` > 120 | `max_connections` is about 180 on 2 GiB |

Every warm Lambda container holds its own connections: one autocommit connection plus up to 4 idle transaction connections. The session settings bound the damage: `statement_timeout` 45 s, `idle_in_transaction_session_timeout` 180 s (frees the locks of a Lambda killed mid-transaction), `idle_session_timeout` 300 s (closes connections of frozen containers). A dropped idle connection is replaced once and logged as `db_reconnect` (WARNING).

Who holds the connections (`application_name` is the Lambda function name):

```sql
SELECT application_name, state, count(*) FROM pg_stat_activity
WHERE datname = 'clouder' GROUP BY 1, 2 ORDER BY 3 DESC;
```

---

## Data protection

`deletion_protection = true`, automated backups for 7 days (point-in-time restore inside that window), and a final snapshot `clouder-prod-postgres-final` if the instance is ever deleted. To delete it deliberately: set `deletion_protection = false` in `infra/postgres.tf`, apply, then destroy.

A restore goes to a new instance (`aws rds restore-db-instance-to-point-in-time`) in the same subnet group and security group, publicly accessible, with IAM auth on; roles come with the data. Not rehearsed on RDS yet: `scripts/restore_drill.py` drills Aurora only. Repointing production at a restored copy is not written yet either: Terraform (AWS provider 5) tracks the instance by its resource id, not its identifier, so the copy has to be imported into the state, and the new resource id changes the `rds-db:connect` ARNs.

---

## pgvector extension

Similar tracks (`audio_embeddings`, migration `20261101_49`) need pgvector. The migrator is not `rds_superuser` (after the clone), so `rds_cutover.py bootstrap` creates `vector` as the master user. The migration's own `CREATE EXTENSION IF NOT EXISTS vector` is then a no-op: PostgreSQL checks for the extension before it checks privileges. CI and `docker-compose.yml` use `pgvector/pgvector:pg16`.

---

## Aurora (rollback standby)

The previous database, Aurora Serverless v2 cluster `clouder-prod-aurora` (`infra/rds.tf`, reached through the RDS Data API), stays auto-paused until the owner deletes it. Its `AURORA_*` env vars stay on the Lambdas because the DB call sites still gate on them, and its managed master secret (`rds!cluster-…`) stays because the Data API path needs it.

- **Rollback:** revert the flip PR (`db_backend` back to `data_api`). Aurora has nothing written since the cutover; that data is lost unless copied back by hand.
- **Clone:** the migration Lambda's `clone_*` actions copied Aurora into RDS at the cutover (`src/collector/db_clone.py`, driven by `scripts/rds_cutover.py`). They refuse to run while `DB_BACKEND=postgres`.
- **Delete:** set `deletion_protection = false` in `infra/rds.tf`, apply, then destroy; it leaves the final snapshot `clouder-prod-aurora-final`. The Data API path, the `AURORA_*` gates and ADR-0014's cold-start concerns go with it.
- The Aurora restore drill (`scripts/restore_drill.py`, [game day 2026-10-11](../postmortems/2026-10-11-game-day-aurora-restore.md)) and the Aurora IAM-flag quirk ([backend gotchas](../backend/gotchas.md)) apply to this cluster only.
