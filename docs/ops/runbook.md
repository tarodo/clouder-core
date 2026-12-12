# Runbook

Incident playbooks for common CLOUDER operational issues. Each entry follows: **Symptom / Diagnosis / Fix**.

---

## API Gateway 503 timeout

**Symptom**

Client receives:

```json
{"message": "Service Unavailable"}
```

This is the API Gateway envelope (capital S, capital U). It is not CLOUDER's error envelope (`{"error_code": "...", "message": "...", "correlation_id": "..."}`). HTTP status is 503.

**Diagnosis**

The Lambda ran past API Gateway's 29 s hard timeout. The Lambda usually completes the work in background.

1. **Long Beatport crawl** — a large `POST /collect_bp_releases` (many pages). The Lambda logs show `beatport_request` / `beatport_response` events but no `collection_completed`.
2. **A slow or blocked query** — the database's `statement_timeout` (45 s) is longer than 29 s. Check the [PostgreSQL alarms](#postgresql-alarms) and `pg_stat_activity` for long-running or waiting statements.

RDS PostgreSQL does not pause, so there is no cold-start 503 anymore (ADR-0014 applied to Aurora only).

**Fix**

- **Immediate**: retry the same request after a few seconds; the run was likely already created.
- A slow query: see [PostgreSQL alarms](#postgresql-alarms).

---

## PostgreSQL alarms

**Symptom**

Alarm `clouder-prod-postgres-connections-high` (> 120 connections), `-cpu-high` (CPU > 60 % for 30 min), `-cpu-credits-low` (< 50 credits) or `-storage-low` (< 3 GB free). Lambdas log `too many clients`, statement timeouts (`QueryCanceled`) or connect timeouts; `db_reconnect` warnings are normal after a quiet period.

**Diagnosis**

Connect as `clouder_agent_ro` ([postgres.md](postgres.md#read-only-role-for-an-agent)) and look at who holds connections and what runs:

```sql
SELECT application_name, state, count(*) FROM pg_stat_activity
WHERE datname = 'clouder' GROUP BY 1, 2 ORDER BY 3 DESC;

SELECT pid, application_name, now() - query_start AS running, wait_event_type, left(query, 120)
FROM pg_stat_activity WHERE state <> 'idle' ORDER BY running DESC NULLS LAST;
```

`application_name` is the Lambda function name. Every warm container holds its own connections (one autocommit plus up to 4 idle transaction connections), so a worker fan-out shows up as many connections from one function.

**Fix**

- **Connections:** lower the busy worker's `*_max_concurrency` in `infra/prod.tfvars` and deploy; in an emergency, pause its event source mapping (as in [API 5xx or Lambda throttles](#api-5xx-or-lambda-throttles)). Idle connections of frozen containers close on their own after 300 s.
- **CPU / credits:** find the heavy query and fix it (an index, a smaller batch). If the load is real, a larger instance class in `infra/postgres.tf`; on a single-AZ instance the change means a few minutes of downtime.
- **Storage:** autoscaling grows the volume up to `max_allocated_storage` (100 GB). Near that cap, raise it in `infra/postgres.tf`.

---

## `processing_status=FAILED_TO_QUEUE`

**Symptom**

A run completes but tracks are not appearing in the canonical DB. Querying the run record shows `processing_status = FAILED_TO_QUEUE`.

**Diagnosis**

Check `processing_outcome` and `processing_reason` on the affected records:

| `processing_outcome` | `processing_reason` | Meaning |
|---------------------|---------------------|---------|
| `DISABLED` | `config_disabled` | `CANONICALIZATION_ENABLED=false` on the API Lambda — routing is turned off, no queue call was attempted |
| `ENQUEUE_FAILED` | `enqueue_exception` | The SQS `SendMessage` call failed; check Lambda logs for the exception |

**Fix**

- `config_disabled`: confirm `CANONICALIZATION_ENABLED=true` is set on `clouder-prod-collector-api`. In prod this is set via Terraform (`-var="canonicalization_enabled=true"`). Verify:
  ```bash
  aws lambda get-function-configuration \
    --function-name clouder-prod-collector-api \
    --query 'Environment.Variables.CANONICALIZATION_ENABLED'
  ```

- `enqueue_exception`: check `CANONICALIZATION_QUEUE_URL` is correct and the Lambda execution role has `sqs:SendMessage` on the queue. Review the Lambda CloudWatch log for the `enqueue_exception` event — it includes the SQS error detail.

---

## DLQ messages

**Symptom**

CloudWatch alarm fires on DLQ depth. The live DLQs are `clouder-prod-canonicalization-dlq`, `clouder-prod-spotify-search-dlq`, `clouder-prod-vendor-match-dlq`, `clouder-prod-label-enrichment-dlq`, `clouder-prod-artist-enrichment-dlq`, `clouder-prod-auto-enrich-dispatch-dlq`, `clouder-prod-comments-collect-dlq`, and `clouder-prod-ml-jobs-dlq` (see [ML worker](#ml-worker-triage-suggestions)).

**Diagnosis**

Common causes:

| Queue | Common cause |
|-------|-------------|
| `label-enrichment-dlq` / `artist-enrichment-dlq` | Upstream AI/search vendor 429 or timeout during enrichment. See [ADR-0016](../adr/0016-label-enrichment.md), [ADR-0017](../adr/0017-artist-enrichment.md). |
| `spotify-search-dlq` | Spotify Client Credentials rate limit; also fires if `SPOTIFY_METADATA_FALLBACK_ENABLED=true` and a large batch times out. |
| `vendor-match-dlq` | Malformed S3 key or missing `clouder_track_id` in the SQS message body. |
| `canonicalization-dlq` | Unhandled exception in `canonicalization_worker`; often a schema mismatch after a Beatport API change. |

**Inspect messages:**

```bash
# Get the DLQ URL
aws sqs get-queue-url --queue-name clouder-prod-canonicalization-dlq

# Receive up to 10 messages (non-destructive, visibility timeout 30s)
aws sqs receive-message \
  --queue-url <DLQ_URL> \
  --max-number-of-messages 10 \
  --visibility-timeout 30 \
  --attribute-names All \
  --message-attribute-names All
```

**Manual replay:**

After fixing the underlying issue, replay from DLQ to the main queue using the SQS console "Start DLQ redrive" feature, or with the AWS CLI:

```bash
aws sqs start-message-move-task \
  --source-arn <DLQ_ARN> \
  --destination-arn <MAIN_QUEUE_ARN>
```

Without `--destination-arn` the messages go back to the queue they came from. Check that the `<queue>-dlq-has-messages` alarm returns to OK once the DLQ is empty: an alarm left in ALARM means messages nobody looked at (from 2026-10-08 20:29 to 10-11 UTC, 11 Spotify messages waited two and a half days, the last 19 hours of them after the fix was deployed).

Retrieve ARNs:

```bash
aws sqs get-queue-attributes \
  --queue-url <QUEUE_URL> \
  --attribute-names QueueArn
```

---

## Refresh-cookie replay revocation

**Symptom**

A user (or dev session) reuses a refresh cookie (e.g. replays a `/auth/refresh` request). The server detects cookie replay and revokes **all** of that user's sessions. Subsequent requests return 401 even with a previously valid access token.

See ADR-0015 for the design rationale.

**Diagnosis**

Refresh-cookie replay detection is intentional and unforgiving — reusing the same refresh cookie indicates a potential token theft scenario, so all sessions are invalidated.

**Fix**

The only recovery path is a fresh login:

1. Clear all cookies in the browser (or `document.cookie` reset in dev tools).
2. Navigate to `/auth/login` and complete the Spotify OAuth flow.

During development, avoid replaying raw HTTP requests that include the `refresh_token` cookie. Use browser-based navigation instead of curl/Postman for session-sensitive flows.

---

## Lambda reserved concurrency trip

**Symptom**

`terraform apply` fails with:

```
InvalidParameterValueException: The requested ReservedConcurrentExecutions ... will leave account-level UnreservedConcurrentExecution below the minimum threshold of 10.
```

Or workers behave as if unthrottled (vendor 429s flowing back through SQS retry → DLQ) despite `enable_lambda_reserved_concurrency=true` being set.

**Diagnosis**

AWS new accounts start with a `ConcurrentExecutions` quota of 10. The reserved concurrency sum for CLOUDER workers is:

| Lambda | Reserved |
|--------|---------|
| `spotify_search_worker` | 3 |
| `vendor_match_worker` | 2 |
| `label_enricher_worker` | 10 |
| `artist_enricher_worker` | 10 |
| **Total** | **25** |

AWS requires at least 10 unreserved concurrent executions in the account. With a quota of 10, reserving 25 is impossible — below the floor — triggering `InvalidParameterValueException`.

Controlled by `var.enable_lambda_reserved_concurrency` in `infra/variables.tf` (default `false`).

**Fix**

1. Request the quota through an AWS Support case ([API 5xx or Lambda throttles](#api-5xx-or-lambda-throttles); 35 or more covers the 10 unreserved floor + 25 reserved). Check that it was approved:
   `aws service-quotas get-service-quota --service-code lambda --quota-code L-B99A9384 --query 'Quota.Value'`

2. After the quota is approved, set the Terraform variable:
   ```hcl
   # infra/prod.tfvars
   enable_lambda_reserved_concurrency = true
   ```

3. Deploy.

The quota has been 1000 since 2026-10-11, so the switch can be turned on; it is off because workers already run under their SQS `maximum_concurrency` caps, and vendor 429s flow to DLQ for retry.

## Nightly dbt build failed

**Symptom**

Alarm `clouder-prod-transform-failed`, or the `clouder-prod-transform` execution ended `FAILED`.

**Diagnosis**

`aws logs tail /aws/codebuild/clouder-prod-dbt --since 12h` — dbt names the failing model or test. A failed data test means bronze delivered something a model's contract rejects; a failed model is usually Athena SQL or permissions.

**Fix**

Fix forward on `main`, then start the state machine by hand (`aws stepfunctions start-execution --state-machine-arn $(cd infra && terraform output -raw transform_state_machine_arn)`). The cards read the last three days from bronze, so two failed nights lose nothing; after a third, days drop until the next successful build catches up. To stop reading silver at once, clear `silver_events_table` and deploy. See [`docs/data/lakehouse.md`](../data/lakehouse.md).

---

## Stale catalog export

**Symptom**

Alarm `clouder-prod-transform-failed`; the CodeBuild log ends with `ERROR STALE` for `source bronze.catalog_export` after a green `dbt build`. Usually `clouder-prod-catalog-export-errors` fired at midnight too.

**Diagnosis**

The 00:00 UTC export did not finish today's snapshot: it writes `clouder_styles` last, so a run that failed or timed out leaves today's partition without it. Check its errors and today's tables:

```bash
aws logs tail /aws/lambda/clouder-prod-catalog-export --since 12h
aws s3 ls "s3://clouder-prod-analytics-lake/bronze/catalog_export/snapshot_dt=$(date -u +%F)/"   # 8 tables, clouder_styles last
```

**Fix**

Fix the cause (usually the database or the 900 s timeout), re-run the export (it takes minutes; the flag stops the CLI from re-invoking it after 60 s), then the transform:

```bash
aws lambda invoke --cli-read-timeout 0 --function-name clouder-prod-catalog-export /dev/stdout
aws stepfunctions start-execution --state-machine-arn $(cd infra && terraform output -raw transform_state_machine_arn)
```

Silver/gold advanced anyway: the build runs before the freshness check and reads only `clouder_tracks`, which the export writes first. The per-style analytics cards read `clouder_styles` from the last three snapshots, so they lose style names after three failed nights.

---

## Contract drift or quarantined records

**Symptom**

Alarm `clouder-prod-contract-drift` or `clouder-prod-quarantined-records`.

**Diagnosis**

`aws logs filter-log-events --log-group-name /aws/lambda/clouder-prod-canonicalization-worker --filter-pattern '{ $.message = "contract_drift" }'` names the drifting fields; quarantined records are in `s3://<raw bucket>/raw/bp/releases/_quarantine/run_id=<run_id>/records.json.gz` with their reasons.

**Fix**

A new upstream field that is fine: add it to `FIELDS` in `src/collector/contracts.py`. A missing, re-typed or emptied field: check what canonicalization reads before acknowledging. Quarantined records: fix the cause upstream, then re-ingest the week (a replay re-reads the same raw object, so it only helps after the contract itself changed). Acknowledging a new field: add it to `FIELDS` and to `OPTIONAL` (older raw objects lack it). See [`docs/data/contracts.md`](../data/contracts.md).

---

## 429 Too Many Requests from the API

**Symptom**

The SPA or a script gets HTTP 429 from API Gateway.

**Diagnosis**

The `$default` stage limits every route to 100 requests/s with a burst of 200 (`infra/api_gateway.tf`). Count 429s per route in the access log: `aws logs filter-log-events --log-group-name /aws/apigateway/clouder-prod-collector-api --filter-pattern '{ $.status = "429" }'`.

**Fix**

A client loop or a script is the usual cause — fix it. If real traffic outgrew the limit, raise `throttling_rate_limit` / `throttling_burst_limit` and deploy.

---

## API 5xx or Lambda throttles

**Symptom**

Alarm `clouder-prod-api-5xx` (5 or more 5xx in 5 minutes), `clouder-prod-<api function>-throttles` (any throttle of the collector, curation, auth handler, authorizer, analytics or telemetry function), or `clouder-prod-lambda-account-concurrency` (account concurrency at 80 % of the quota for 3 minutes).

**Diagnosis**

Most likely background workers filled the account's concurrency pool, which every function shares. A triage block finalize fans out into enrichment and comment jobs, one per track; each SQS worker is capped (`*_max_concurrency` in `infra/variables.tf`), and the caps plus room for the API must fit the quota (`infra/concurrency.tf`, checked by `tests/unit/test_concurrency_infra.py`). See the [2026-10-11 postmortem](../postmortems/2026-10-11-api-throttled-by-worker-burst.md).

```bash
# The quota the account has now (1000 since 2026-10-11)
aws service-quotas get-service-quota --service-code lambda --quota-code L-B99A9384 --query 'Quota.Value'
# Who was throttled, and when
aws cloudwatch get-metric-statistics --namespace AWS/Lambda --metric-name Throttles \
  --dimensions Name=FunctionName,Value=clouder-prod-collector-api \
  --start-time <utc-start> --end-time <utc-end> --period 300 --statistics Sum
```

**Fix**

Lower the busy worker's cap (`*_max_concurrency` in `infra/prod.tfvars`) and deploy; in an emergency, pause its trigger with `aws lambda update-event-source-mapping --uuid <uuid> --no-enabled` (the next deploy turns it back on). Queued jobs wait in SQS; nothing is lost.

The account had been lowered to 10, below the AWS default of 1000, and the Service Quotas API refused a value below that default (the 2026-10-11 deploy failed asking it for 100). A request for 1000 through Service Quotas → Lambda → Concurrent executions was approved the same day. To change it again, request it there (or open a support case for a value below the default) and keep `lambda_concurrency_quota` in `infra/concurrency.tf` equal to what the account has: `test_worker_caps_leave_room_for_the_api` checks the worker caps against it, and the account-concurrency alarm follows the real quota on its own.

---

## Spotify search paused (rate-limit ban)

**Symptom**

Tracks stay without a Spotify link; the worker logs `spotify_search_paused` (`reason`: `rate_limited`, then `trigger_dropped` / `resume`) with `retry_after` in seconds.

**Diagnosis**

Spotify answered 429 with a Retry-After over 120 s. The ban end is in `vendor_rate_limits` (`vendor = 'spotify'`). Note the call rate that led to it: `ConcurrentExecutions` of `clouder-prod-spotify-search-worker` (capped at 2) and the `spotify_search_completed` volume.

**Fix**

Nothing: the resume message starts the search when the ban ends. If bans repeat, raise `spotify_min_request_interval_ms` or lower `spotify_search_max_concurrency` (Terraform variables).

---

## YouTube search (start, pause, pace)

**What runs**

`clouder-prod-youtube-search-worker` searches the catalog on YouTube Music, one batch an hour. The EventBridge rule `clouder-prod-youtube-search-hourly` queues `{"batch_size": 250}` (`youtube_search_batch_size`); nothing else queues searches, neither ingest nor the worker itself. A batch claims the newest releases not yet searched (`publish_date` descending), so a fresh ingest is searched within the next runs and the rest of the catalog follows, newest to oldest. At the 2 s pace a batch takes about 13 minutes (6k tracks a day, above the ~4k a day ingest brings); what the deadline cuts off waits for the next run. A bigger batch would outrun the 15-minute Lambda timeout; a faster rate would overlap runs. The audio analyzer follows the same order over tracks with a YT Music match. Each run first reconciles YouTube with Spotify, in the database only (`youtube_reviews_reconciled`, `closed` / `reopened`). It closes the reviews of tracks Spotify could not find, reopens for search those Spotify found later, and searches once more the tracks first searched within 4 days of release, 4 days on (`second_chance`). Per track it logs `youtube_search_result` (`outcome`: `auto` / `review` / `no_match` / `video_only` / `error`, `request_count`, `video_found`), per batch `youtube_search_completed`.

**Run a batch now** (without waiting for the schedule):

```bash
aws sqs send-message \
  --queue-url "$(aws sqs get-queue-url --queue-name clouder-prod-youtube-search --query QueueUrl --output text)" \
  --message-body '{"batch_size":250}'
```

**Ban.** On HTTP 429/403 or a "not a bot" gate the worker logs `youtube_search_paused reason=banned` and writes `vendor_rate_limits` (`vendor = 'ytmusic'`) for `youtube_search_ban_seconds`; scheduled batches are dropped (`reason=trigger_dropped`) until it is over. If bans repeat, raise `youtube_search_min_interval_ms` (Terraform variable; 2000 = 0.5 req/s).

**Stop it:** `aws events disable-rule --name clouder-prod-youtube-search-hourly` (`enable-rule` to resume; the next `terraform apply` enables it again). Claimed tracks stay safe.

**Errors in a row.** Five failed searches in a row (an HTML block page, timeouts) pause the sweep like a ban: `youtube_search_paused reason=error_streak`. Isolated failures are logged as `outcome=error` and marked searched.

**Watch it** (Logs Insights on `/aws/lambda/clouder-prod-youtube-search-worker`):

```
filter message = "youtube_search_result" | stats count(*) by outcome
```

---

## Telemetry delivery stalled

**Symptom**

Alarm `clouder-prod-telemetry-delivery-freshness`: Firehose records waited over 15 minutes for S3 delivery (the buffer is 300 s).

**Diagnosis**

`aws firehose describe-delivery-stream --delivery-stream-name clouder-prod-telemetry` (look at `Destinations[0].ExtendedS3DestinationDescription` and recent errors), and the Firehose error log group. Usual causes: the delivery role lost S3/Glue access, or the Glue table schema no longer matches the Parquet conversion.

**Fix**

Restore the permission or the schema through Terraform; Firehose retries for 24 h, so data buffered meanwhile is delivered once the cause is gone.

---

## Auto-ingest run failed

**Symptom**

Alarm `clouder-prod-auto-ingest-failed`, or the admin's Auto-ingest panel shows a failed last run.

**Diagnosis**

`aws logs filter-log-events --log-group-name /aws/lambda/clouder-prod-auto-ingest --filter-pattern '{ $.message = "auto_ingest_run_failed" }'`. A login failure carries `phase` (the step) and `status_code`; a run whose every period failed carries `count` / `runs_failed`, and the per-pair errors are in the panel's last run. Check the login alone with the `auth_check` invoke in [`docs/data/auto-ingest.md`](../data/auto-ingest.md#operating-it).

**Fix**

- `credentials`: the SSM parameters are missing or unreadable — add the GitHub secrets `BEATPORT_USERNAME` / `BEATPORT_PASSWORD` (environment `production`) and run the Deploy workflow by hand.
- `client_id` (`missing`): the GitHub secret `BEATPORT_CLIENT_ID` is unset — add it (current id: the JS of `https://api.beatport.com/v4/docs/`) and run Deploy by hand.
- `login` 401/403: the password changed — update the GitHub secret, redeploy.
- `authorize` / `token`: first suspect a rotated client id — take the current one from the JS of `https://api.beatport.com/v4/docs/`, set the GitHub secret `BEATPORT_CLIENT_ID`, run Deploy by hand, rerun `auth_check`. If that does not help, Beatport changed its login flow — disable auto-ingest in the admin; manual ingest with a pasted token still works.
- `catalog_auth`: login worked but the catalog API rejected the token (401/403) — check the account's catalog access; no pair was charged.
- Every period failed with the same Beatport error: an upstream outage; the next planned run retries.
- The panel shows **interrupted** and the log has a `[ERROR]` with no `auto_ingest_run_failed`: the Lambda died mid-run and left its progress record (e.g. the Lambda timeout). The lease lapses in 15 minutes; the next planned run, or "Run now", picks up its pairs.

---

## Enrichment vendor out of credit

**Symptom**

Alarm `clouder-prod-enrichment-out-of-credit`.

**Diagnosis**

`aws logs filter-log-events --log-group-name /aws/lambda/clouder-prod-label-enricher-worker --filter-pattern '?"402 Payment Required" ?insufficient_quota'` (same for `clouder-prod-artist-enricher-worker`). The `error_message` names the vendor: `api.tavily.com` / DeepSeek answer 402 Payment Required, OpenAI answers 429 with `insufficient_quota`. `socials_resolver_error` is the social-links step (Tavily); `enrichment_vendor_error` is a vendor call of the run, with `vendor`.

**Fix**

Top up the vendor account. Runs keep going without that vendor meanwhile; re-run the affected labels or artists from the admin if their result matters.

---

## Auto-ingest stuck pairs

**Symptom**

The Auto-ingest panel lists a style × week under "Stuck": its last three automatic attempts within a week failed (the fetch, or the canonicalization of the run it created), so the planner skips it.

**Fix**

Read the listed error (`canonicalization failed` points at the worker logs for that run). Ingest the week by hand from the coverage matrix; once the run completes, the pair leaves the list. Otherwise it is retried automatically once its attempts are a week old.

---

## Disable auto-ingest

Admin → Coverage → Auto-ingest: switch off and Save — pending runs are deleted and nothing is planned. Emergency stop without the admin (reset by the next deploy): `aws lambda put-function-concurrency --function-name clouder-prod-auto-ingest --reserved-concurrent-executions 0`.

---

## Reprocess raw data (backfill)

**When**

- A canonicalization change must reach tracks already in the catalog.
- A run is stuck in `FAILED` or `RAW_SAVED` and is still the latest run for its raw object (a later re-ingest of the same style and week overwrote the object otherwise; such a run is superseded and is closed by hand).

**Fix**

Start the `clouder-prod-backfill` state machine with a dry run (`--input '{}'`, optionally `style_ids`, `since`, `until`), read the `summary` in the execution output (a failed execution has none; its cause lists the failed run ids), then run it again with `"dry_run": false`. Commands and inputs: [`backfill.md`](backfill.md). No Beatport token is needed.

---

## Rotate the JWT signing key

**When:** the key may have leaked; anyone gained read access to the Terraform state or to `/clouder/auth/*`; or on a new account (it creates the parameter).

**Effect:** every user is signed out — access and refresh tokens are both JWTs signed with this key. Old tokens stop working within 20 minutes: warm Lambdas re-read the key every 5 minutes and API Gateway caches authorizer answers for 15 more. Until then a token signed by one container can be rejected by another, so rotate when nobody is curating.

**Order:** rotate only after the deploy that took the key out of Terraform (2026-10-11, ADR-0028) has applied — a refresh before that would copy the new key into a state version.

```bash
.venv/bin/python scripts/rotate_jwt_key.py   # us-east-1; prints the new SSM version, never the key
```

Terraform does not manage this parameter (ADR-0028): a deploy never changes it, and `terraform plan` never reads it.

---

## Analysis service token

The audio analyzer (clouder-analyzer, on the owner's PC) calls `/v1/analysis/*` with a `svc_…` token. AWS stores only its SHA-256, in the SSM parameter `/clouder/auth/analysis_service_token_sha256`. Terraform does not manage that parameter, the same way it leaves out the JWT key (ADR-0028). Without the parameter, every analyzer call gets 401 and nothing else changes.

**Create or rotate.** Generate the token on the PC, inside the analyzer's checkout. The token goes into `.env` and only the hash is printed (Windows PowerShell 5.1):

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
$tok = 'svc_' + [Convert]::ToBase64String($b).TrimEnd('=').Replace('+','-').Replace('/','_')
$lines = @(Get-Content .env | Where-Object { $_ -notmatch '^CLOUDER_SERVICE_TOKEN=' }) + "CLOUDER_SERVICE_TOKEN=$tok"
[IO.File]::WriteAllLines("$PWD\.env", [string[]]$lines)   # UTF-8 without BOM
[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::ASCII.GetBytes($tok))).Replace('-','').ToLower()
```

Then, from a machine with AWS access, store the printed hash:

```bash
aws ssm put-parameter --name /clouder/auth/analysis_service_token_sha256 \
  --type SecureString --overwrite --value <hash>
```

Restart the analyzer (`docker compose up -d`). It takes up to 20 minutes for a new hash to apply, and for an old token to stop working: warm authorizers re-read the parameter every 5 minutes, and API Gateway caches their answers for 15 more.

**Revoke.** `aws ssm delete-parameter --name /clouder/auth/analysis_service_token_sha256`.

**Requeue.** `POST /admin/analysis/requeue` with an admin JWT, for example `{"analyzer": "ai_lofcz", "scope": "recent", "days": 7}`. The scope is `all`, `categories` or `recent`; add `"include_failed": true` to also retry final failures. The next claim hands those tracks out again; live leases are never touched. The requeue deletes the old results, so their AI badges disappear until the analyzer's next daily run re-analyzes them.

---

## Analyzer silent

Alarm `clouder-prod-analyzer-silent`: `POST /v1/analysis/results` accepted nothing for 12 hours. The analyzer posts its results when a batch ends, at most ~11 hours apart while it works, so half a quiet day means it stopped: the PC is off or offline, or the container is down. AWS itself is fine.

On the PC:

```powershell
docker ps                                   # clouder-analyzer-analyzer-1 should be Up
docker logs --since 1h clouder-analyzer-analyzer-1 2>&1 | Select-String '"analysis_'
```

`analysis_api_unavailable` with `ConnectError` means the PC has no network (2026-11-10: four days offline, until a hard reset). A container that is not running: `docker compose up -d` in the analyzer's checkout; if it does not start, see **Analyzer GPU** under [ML worker](#ml-worker-triage-suggestions).

A stopped batch costs nothing: its leases expire after 12 hours and a later claim hands the tracks out again. The alarm clears with the next accepted results. Right after the alarm is created it fires once, until the first results arrive.

---

## ML worker (triage suggestions)

**What runs**

`clouder-prod-ml-worker` takes one message at a time from `clouder-prod-ml-jobs` (Lambda timeout 900 s, visibility 960 s; after 3 receives a message moves to `clouder-prod-ml-jobs-dlq`).

- `retrain {user_id, style_id}` comes from triage, best-effort: a finalize, or the 150th STAGING / DISCARD placement since the model trained. At most one request per pair per hour (`ml_models.retrain_requested_at`). The worker trains on the labels' profiles (`s3://clouder-prod-audio-features/features/`), writes `models/<user_id>/<style_id>/v<n>-<hex>.npz`, saves the `ml_models` row and queues `score_style`. Logs `ml_retrain_saved` (`model_version`, `count` = rows the keep head used, `duration_ms`, `max_rss_mb`), `ml_retrain_superseded` or `ml_retrain_too_few_labels`.
- `score_style` scores the style's profiled tracks, 2 000 per message, each queueing the next page; a page for an older model version is dropped.
- `score {video_ids}` comes from `POST /v1/analysis/features` (new analyzer profiles): every model of the videos' styles scores them.

**Retrain by hand** (skips the hourly dedupe; `user_id` is `users.id`, 32 hex digits without dashes):

```bash
aws sqs send-message \
  --queue-url "$(aws sqs get-queue-url --queue-name clouder-prod-ml-jobs --query QueueUrl --output text)" \
  --message-body '{"type":"retrain","user_id":"<users.id>","style_id":"<style id>"}'
```

**Redrive the DLQ** after the fix is deployed. Without `--destination-arn` the messages go back to `clouder-prod-ml-jobs`; a stale `score_style` is dropped by the worker.

```bash
DLQ=$(aws sqs get-queue-url --queue-name clouder-prod-ml-jobs-dlq --query QueueUrl --output text)
aws sqs start-message-move-task --source-arn \
  "$(aws sqs get-queue-attributes --queue-url "$DLQ" --attribute-names QueueArn --query Attributes.QueueArn --output text)"
```

**Memory.** The account caps Lambda memory at 3008 MB; Terraform cannot raise it. A run killed for memory has no Python traceback, only:

```
Error: Runtime exited with error: signal: killed Runtime.ExitError
REPORT RequestId: ... Memory Size: 3008 MB Max Memory Used: 3008 MB
```

`Max Memory Used` at (or within a few MB of) `Memory Size` is the sign; SQS retries the message and then moves it to the DLQ. The first retrain (3 229 rows × 16 778 features, float64 then) peaked at 3 001 MB. Training is now float32 throughout and the keep head takes at most the newest `MAX_TRAIN_ROWS` = 4 500 rows (`src/collector/ml/model.py`; `ml_models.metrics.rows_total` keeps the uncapped count), an estimated 2.1–2.3 GB peak. The profile buffer still holds every labelled video (67 KB each), about 67 MB more per 1 000 rows past the cap. Watch it in Logs Insights on `/aws/lambda/clouder-prod-ml-worker`; `max_rss_mb` is the container's peak so far, so a warm container reports the largest run it has served:

```
filter message = "ml_retrain_saved" | fields @timestamp, count, max_rss_mb, duration_ms
```

If it nears 3008, lower `MAX_TRAIN_ROWS`. The real fix is an AWS Support request to raise the account's Lambda memory limit to 10 240 MB, then a larger `memory_size` and no cap.

**Analyzer GPU.** The analyzer's `compose.yaml` reserves the NVIDIA GPU for the whole `analyzer` service. Without a working NVIDIA container runtime on the PC (after a driver or Docker Desktop update, or with WSL GPU support off), the container does not start at all: no light profiles, so no new suggestions, and no AI-detector results either (the `ai_lofcz` pair runs in the same container). Docker reports `could not select device driver "nvidia" with capabilities: [[gpu]]`. Check the runtime with `docker run --rm --gpus all ubuntu nvidia-smi`, fix it, then `docker compose up -d`.

---

## Running a one-off script against prod

**When**

Backfills and repair scripts under `scripts/` (e.g. `backfill_spotify_import_artists.py`) run from a laptop against prod. They reach the database through the same client as the Lambdas (`PgClient` when `DB_BACKEND=postgres`), so they need the same environment the Lambdas get — but nothing sets it locally, and there is no committed `.env`.

**Get the env from a deployed Lambda** (ground truth — whatever the Lambda reads is what the settings classes expect):

```bash
aws lambda get-function-configuration --function-name clouder-prod-curation \
  --query "Environment.Variables" --output json
```

The values a DB/queue/Spotify script typically needs:

```bash
export PYTHONPATH=src
export AWS_REGION='us-east-1'   # the IAM token needs it; Lambda sets it, a laptop does not
export DB_BACKEND='postgres' DB_HOST='<postgres endpoint>' DB_PORT='5432' DB_NAME='clouder' DB_USER='clouder_app'
# Still read by the call-site gates while Aurora exists:
export AURORA_CLUSTER_ARN='arn:aws:rds:us-east-1:<acct>:cluster:clouder-prod-aurora'
export AURORA_SECRET_ARN='arn:aws:secretsmanager:us-east-1:<acct>:secret:rds!cluster-...'
export AURORA_DATABASE='clouder'
export VENDOR_MATCH_QUEUE_URL='https://sqs.us-east-1.amazonaws.com/<acct>/clouder-prod-vendor-match'
# Spotify client-credentials come from SSM, by parameter NAME:
export SPOTIFY_CLIENT_ID_SSM_PARAMETER='/clouder/spotify/client_id'
export SPOTIFY_CLIENT_SECRET_SSM_PARAMETER='/clouder/spotify/client_secret'
export RAW_BUCKET_NAME='beatport-prod-raw-<acct>'   # required by SpotifyWorkerSettings even when unused
```

**Rules**

- Your AWS identity signs the IAM token, so it needs `rds-db:connect` on `clouder_app`; the endpoint is public and TLS-only.
- Use `.venv/bin/python`, not `python3` — these scripts import project dependencies. `PYTHONPATH=src` is required (`pytest.ini` sets it for the test runner only).
- **Always dry-run first.** Scripts default to read-only and take `--apply` to write; check the printed plan before applying.
- `RAW_BUCKET_NAME` is one of the deliberate `beatport-prod-*` survivors (see [backend/gotchas.md](../backend/gotchas.md)); everything else is `clouder-prod-*`.

## Analytics: checks

Analytics reads the lake live; the only bootstrap step is for the silver history: after the first green dbt build, set the Terraform variable `silver_events_table = "clouder_silver.events"` (until then the Lambda reads bronze only). Home cards and `/admin/analytics` show data as soon as telemetry lands (Firehose buffers ~5 min). Telemetry must be on in the frontend build (`VITE_TELEMETRY_ENABLED=true`, default in `scripts/deploy_frontend.sh`).

**Guardrails.** The workgroup enforces its own settings (results always land in `athena-results/`, expiring after 7 days) and cancels any single query that scans more than 10 GiB — the largest scan so far is a few hundred MB. A query cancelled with "Bytes scanned limit was exceeded" usually means a missing `dt` filter: add the partition predicate rather than raising the cap.

**Smoke test the ingest:**

```bash
aws s3 ls "s3://clouder-prod-analytics-lake/bronze/events/" | tail -3   # today's dt=... prefix
# Athena (workgroup beatport-prod-analytics, db clouder_analytics):
#   SELECT event_name, count(*) FROM bronze_events WHERE dt = '<today>' GROUP BY 1;
```

**Catalog snapshot (track → style dictionary)** runs nightly at 00:00 UTC (`clouder-prod-catalog-export`). Run it by hand after a deploy or if a night was missed:

```bash
aws lambda invoke --cli-read-timeout 0 --function-name clouder-prod-catalog-export /dev/stdout   # {"snapshot_dt": ..., "counts": {...}}
aws s3 ls "s3://clouder-prod-analytics-lake/bronze/catalog_export/" | tail -2
```

Snapshots older than 14 days expire (bucket lifecycle).
