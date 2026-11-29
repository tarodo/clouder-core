# Aurora

CLOUDER uses Amazon Aurora PostgreSQL Serverless v2 (`engine_version = "16.13"`, single writer instance `db.serverless`; AWS applies minor upgrades itself and Terraform ignores that drift: on 2026-11-16 it moved 16.11 to 16.13, and the pinned version then failed every deploy with "Cannot upgrade aurora-postgresql from 16.13 to 16.11"). All Lambda runtime DB access goes through the RDS Data API (`src/collector/data_api.py`), not psycopg. psycopg is used only by the migration Lambda and local Alembic runs.

Cluster identifier: `clouder-prod-aurora` (from `infra/main.tf` `local.db_cluster_identifier` = `${local.name_prefix}-aurora`). Defined in `infra/rds.tf`. Verified live 2026-07-16 — the subnet group is `clouder-prod-aurora-subnets`, the master secret is RDS-managed (`rds!cluster-…`).

---

## Serverless v2 scaling

Controlled by three Terraform variables (`infra/variables.tf`):

| Variable | Default | Meaning |
|----------|---------|---------|
| `aurora_serverless_min_acu` | `0` | Minimum ACU. `0` enables auto-pause after idle timeout. `0.5` keeps the instance always warm. |
| `aurora_serverless_max_acu` | `2` | Maximum ACU — cap for burst scaling. |
| `aurora_auto_pause_seconds` | `300` | Seconds of inactivity before Aurora pauses. **Only effective when `min_acu = 0`.** Ignored when `min_acu >= 0.5`. |

Current production configuration: `min_acu=0`, `aurora_auto_pause_seconds=300`.

Trade-off: `min_acu=0` removes the cost of an always-warm `min_acu=0.5` cluster. The cost is a cold-start latency risk: the first request after 300 s of inactivity may time out through API Gateway's 29 s hard limit (see [Cold-start behaviour](#cold-start-behaviour) below).

To eliminate cold-start 503s at the cost of the above savings:

```hcl
# infra/terraform.tfvars (or -var flag)
aurora_serverless_min_acu = 0.5
```

See ADR-0014 for the cost/latency trade-off analysis.

---

## IAM authentication

`infra/rds.tf` sets `iam_database_authentication_enabled = true` on the cluster. However, the flag does not reliably persist via Terraform apply on Aurora Serverless v2 — a known AWS quirk.

**Verify the flag is actually set:**

```bash
aws rds describe-db-clusters \
  --db-cluster-identifier clouder-prod-aurora \
  --query 'DBClusters[0].IAMDatabaseAuthenticationEnabled'
```

If the result is `false` after `terraform apply`, force it manually:

```bash
aws rds modify-db-cluster \
  --db-cluster-identifier clouder-prod-aurora \
  --enable-iam-database-authentication \
  --apply-immediately
```

IAM auth is required by the migration Lambda in `iam` mode (`AURORA_AUTH_MODE=iam`). The migration Lambda calls `rds.generate_db_auth_token()` for the `clouder_migrator` role and uses the token as a password in the psycopg connection string. See `src/collector/migration_handler.py`.

See ADR-0005 for the decision to use IAM auth for the migration Lambda.

---

## Migrator role IAM grant

The `clouder_migrator` PostgreSQL role cannot self-grant the `rds_iam` permission — it must be granted by the master user (`clouder_admin`).

Run this **once** after cluster creation, as master user:

```sql
GRANT rds_iam TO clouder_migrator;
```

Execute via one of:

- **RDS Query Editor** in the AWS Console: connect using the `rds!cluster-...` Secrets Manager ARN, then run the `GRANT` statement.
- **Data API directly**:
  ```bash
  aws rds-data execute-statement \
    --resource-arn "$(cd infra && terraform output -raw aurora_cluster_arn)" \
    --secret-arn "$(cd infra && terraform output -raw aurora_secret_arn)" \
    --database clouder \
    --sql "GRANT rds_iam TO clouder_migrator;"
  ```

This step is not managed by Terraform and must be re-run if the cluster is rebuilt from scratch.

---

## Read-only role for an agent

`clouder_agent_ro` lets a coding agent read production through the Data API without being able to change it:
- `SELECT` on every table, nothing else;
- `user_vendor_tokens`, `user_sessions` and `users.email` closed;
- read-only transactions by default and a 30 s statement timeout.

The migrator owns the tables but cannot create roles; the master user can create roles but owns no tables. So it takes two steps:

1. The master user runs `PYTHONPATH=src .venv/bin/python scripts/create_agent_reader.py`. It creates the role, makes it read-only and sets a random password. The password is sent as a SCRAM verifier, so the plaintext never reaches the database or its logs. The script stores `{username, password}` in Secrets Manager as `clouder/agent/aurora-readonly` and prints only the secret ARN. A rerun rotates the password.
2. Migration `20261021_41` grants the reads. Run step 1 before the migration reaches production: if the role is missing there, the migration stops the deploy and names the script.

Tables from later migrations become readable on their own. `tests/db/test_agent_reader_role_pg.py` fails on any readable column that looks like a token, password or email, so a new secrets table has to be closed in a migration. Queries pass the agent secret instead of the master one:

```bash
aws rds-data execute-statement --resource-arn <cluster ARN> --secret-arn <agent secret ARN> \
  --database clouder --sql "SELECT count(*) FROM clouder_tracks"
```

---

## Master RDS secret retention

The auto-generated secret `rds!cluster-...` (managed by Secrets Manager via `manage_master_user_password = true` in `infra/rds.tf`) is **required at runtime** by all non-migration Lambdas. They pass it to the RDS Data API (`rds-data:ExecuteStatement`) as the `secretArn` parameter in every call.

**Do NOT delete this secret after an IAM auth cutover.** The IAM cutover only changes how the migration Lambda authenticates — the runtime Lambdas (collector, canonicalization worker, search workers, vendor match) always use the Data API with the master secret.

Retrieve the current secret ARN:

```bash
cd infra && terraform output -raw aurora_secret_arn
```

---

## Cold-start behaviour

When `aurora_serverless_min_acu = 0` and no requests have arrived in the past 300 s, Aurora enters a paused state. The first inbound request triggers a resume that typically takes 15–25 s.

API Gateway has a **hard 29 s timeout**. A request that arrives during an Aurora cold start may exceed this limit. The response received by the client is:

```json
{"message": "Service Unavailable"}
```

This envelope is API Gateway's format (capital S, capital U) — it is **not** CLOUDER's error envelope (`{"error_code": "...", "message": "...", "correlation_id": "..."}`).

The Lambda usually completes the work in the background even after API GW times out. Retry the same request after a few seconds.

Distinguishing Aurora cold-start from other 503 causes:

- Aurora cold-start: happens on the first request after an idle period. The Lambda's CloudWatch log group shows no log lines for the request (Lambda was not invoked at all, or Aurora connection timed out before handler body ran).
- API GW timeout on a long Beatport crawl: Lambda log shows `request_received` but no `collection_completed`.

**Fix**: set `aurora_serverless_min_acu = 0.5` in `infra/terraform.tfvars` if first-request latency matters more than the cost of keeping 0.5 ACU warm.

## Data protection

The cluster has `deletion_protection = true`, keeps automated backups for 7 days (point-in-time restore inside that window) and writes a final snapshot (`clouder-prod-aurora-final`) if it is ever deleted. To delete it deliberately: set `deletion_protection = false` in `infra/rds.tf`, apply, then destroy. A restore goes to a new cluster. `scripts/restore_drill.py restore` does it end to end — latest restorable time, production subnets and security group, a writer, the managed master secret, the Data API — and `verify` compares row counts and newest timestamps with production; rehearsed on 2026-10-11 in 16 min 46 s with identical counts ([game day](../postmortems/2026-10-11-game-day-aurora-restore.md)).

**Repoint (not rehearsed yet).** Terraform tracks the cluster and its writer by identifier, so the restored copy takes over the production identifiers:

1. Rename the damaged cluster and writer out of the way: `aws rds modify-db-cluster --db-cluster-identifier clouder-prod-aurora --new-db-cluster-identifier clouder-prod-aurora-broken --apply-immediately` and the same with `modify-db-instance` for `clouder-prod-aurora-writer`.
2. Restore to the time before the damage (`--restore-to-time`, not the latest time) under the identifiers `clouder-prod-aurora` / `clouder-prod-aurora-writer`, with the managed master secret and the Data API, as the drill script does.
3. Deploy: the refresh picks up the new master secret, and the apply updates the Lambdas that read it. Keep `-broken` until the data is checked; it keeps deletion protection.

## pgvector extension

Similar tracks (`audio_embeddings`, migration `20261101_49`) need pgvector. On Aurora it is superuser-only (`trusted = false`), and the migrator is not `rds_superuser`, so the master user creates it once before the migration reaches production:

```bash
aws rds-data execute-statement --database clouder \
  --resource-arn "$(aws rds describe-db-clusters --db-cluster-identifier clouder-prod-aurora --query 'DBClusters[0].DBClusterArn' --output text)" \
  --secret-arn "$(aws rds describe-db-clusters --db-cluster-identifier clouder-prod-aurora --query 'DBClusters[0].MasterUserSecret.SecretArn' --output text)" \
  --sql "CREATE EXTENSION IF NOT EXISTS vector"
```

Done on prod 2026-11-01 (0.8.0, owner `rdsadmin`). The migration's own `CREATE EXTENSION IF NOT EXISTS vector` is then a no-op: PostgreSQL checks for the extension before it checks privileges. CI and `docker-compose.yml` use `pgvector/pgvector:pg16`.
