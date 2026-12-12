# ── Lambda groups ────────────────────────────────────────────────
# API-facing Lambdas sit behind API Gateway (29s hard timeout).
# A high p95 here predicts user-visible 503s.
locals {
  api_lambdas = {
    collector       = aws_lambda_function.collector.function_name
    auth_handler    = aws_lambda_function.auth_handler.function_name
    auth_authorizer = aws_lambda_function.auth_authorizer.function_name
    curation        = aws_lambda_function.curation.function_name
  }

  # Async SQS-driven workers. Long durations are expected (timeouts up to
  # 900s for canonicalization / spotify_search). Errors still matter.
  worker_lambdas = {
    canonicalization = aws_lambda_function.canonicalization_worker.function_name
    spotify_search   = aws_lambda_function.spotify_search_worker.function_name
    youtube_search   = aws_lambda_function.youtube_search_worker.function_name
    vendor_match     = aws_lambda_function.vendor_match_worker.function_name
    label_enricher   = aws_lambda_function.label_enricher_worker.function_name
    data_quality     = aws_lambda_function.data_quality.function_name
    auto_ingest      = aws_lambda_function.auto_ingest.function_name
  }

  # Everything else: errors only. Analytics answers through Athena in seconds,
  # so it stays out of the API p95 latency alarms.
  other_lambdas = {
    analytics_api        = aws_lambda_function.analytics.function_name
    telemetry            = aws_lambda_function.telemetry.function_name
    artist_enricher      = aws_lambda_function.artist_enricher_worker.function_name
    auto_enrich_dispatch = aws_lambda_function.auto_enrich_dispatch_worker.function_name
    comments_collect     = aws_lambda_function.comments_collect_worker.function_name
    ml_worker            = aws_lambda_function.ml_worker.function_name
    backfill             = aws_lambda_function.backfill.function_name
    catalog_export       = aws_lambda_function.catalog_export.function_name
    db_migration         = aws_lambda_function.db_migration.function_name
  }

  all_lambdas = merge(local.api_lambdas, local.worker_lambdas, local.other_lambdas)
}

# ── Lambda errors (all functions) ────────────────────────────────
# treat_missing_data = notBreaching keeps rarely-invoked Lambdas
# (collector, auth_*) from false-alarming on idle. Trade-off: a fully
# broken Lambda emitting zero invocations also won't fire — acceptable
# for the single-tenant phase, revisit when wiring real paging.
resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each = local.all_lambdas

  alarm_name          = "${each.value}-errors"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_description   = "Lambda ${each.value} reported at least one error in 5 minutes"

  dimensions = {
    FunctionName = each.value
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── Lambda duration p95 (API-facing only) ────────────────────────
# 20s threshold = 9s buffer before API GW 29s timeout. Async workers
# excluded because their normal duration exceeds 20s by design.
resource "aws_cloudwatch_metric_alarm" "lambda_duration_p95" {
  for_each = local.api_lambdas

  alarm_name          = "${each.value}-duration-p95"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = 300
  extended_statistic  = "p95"
  threshold           = 20000
  treat_missing_data  = "notBreaching"
  alarm_description   = "Lambda ${each.value} p95 latency > 20s — approaching API GW 29s timeout"

  dimensions = {
    FunctionName = each.value
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── API throttles and 5xx ────────────────────────────────────────
# The errors alarms see neither: a throttled invocation is not a function error, and
# API Gateway's 5xx (throttles, timeouts) never reach the function. On 2026-10-11 the
# API answered 16 × 5xx while workers held every slot, and nothing fired.
resource "aws_cloudwatch_metric_alarm" "api_throttles" {
  for_each = local.api_functions

  alarm_name          = "${each.value.function_name}-throttles"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "Throttles"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_description   = "Lambda ${each.value.function_name} was throttled: the account concurrency pool is full (docs/ops/runbook.md#api-5xx-or-lambda-throttles)"

  dimensions = {
    FunctionName = each.value.function_name
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${local.name_prefix}-api-5xx"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "5xx"
  namespace           = "AWS/ApiGateway"
  period              = 300
  statistic           = "Sum"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_description   = "The API answered 5xx at least 5 times in 5 minutes; a single 503 after an Aurora resume is expected (docs/ops/runbook.md#api-5xx-or-lambda-throttles)"

  dimensions = {
    ApiId = aws_apigatewayv2_api.collector.id
    Stage = aws_apigatewayv2_stage.default.name
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── Lambda throttles (label_enricher) ────────────────────────────
# Only meaningful when reserved concurrency caps the function — without
# the cap, AWS won't throttle. Fires on the first throttled invocation
# within 5 minutes so saturated vendor calls don't silently drop labels.
resource "aws_cloudwatch_metric_alarm" "label_enricher_throttles" {
  count = var.enable_lambda_reserved_concurrency ? 1 : 0

  alarm_name          = "${aws_lambda_function.label_enricher_worker.function_name}-throttles"
  namespace           = "AWS/Lambda"
  metric_name         = "Throttles"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_description   = "label_enricher throttled — reserved concurrency saturated"

  dimensions = {
    FunctionName = aws_lambda_function.label_enricher_worker.function_name
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── Aurora alarms ────────────────────────────────────────────────
# YouTube search runs and the nightly jobs hold the cap for up to 15 min (5-min averages,
# 2026-11); only half an hour there is a shortage worth a mail.
resource "aws_cloudwatch_metric_alarm" "aurora_acu_near_max" {
  alarm_name          = "${aws_rds_cluster.aurora.cluster_identifier}-acu-near-max"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 6
  metric_name         = "ServerlessDatabaseCapacity"
  namespace           = "AWS/RDS"
  period              = 300
  statistic           = "Average"
  threshold           = var.aurora_serverless_max_acu * 0.9
  treat_missing_data  = "notBreaching"
  alarm_description   = "Aurora ACU > 90% of max for 30 min — bump max_acu or optimize queries"

  dimensions = {
    DBClusterIdentifier = aws_rds_cluster.aurora.cluster_identifier
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── RDS PostgreSQL alarms ────────────────────────────────────────
# A burstable t4g: sustained CPU drains the credits, and at zero it runs at baseline.
# max_connections is ~180 on 2 GiB, and every warm Lambda container holds its own.
locals {
  postgres_alarms = {
    cpu-high         = { metric = "CPUUtilization", op = "GreaterThanThreshold", threshold = 60, periods = 6, why = "CPU > 60% for 30 min: burst credits are draining" }
    cpu-credits-low  = { metric = "CPUCreditBalance", op = "LessThanThreshold", threshold = 50, periods = 1, why = "CPU credits < 50: close to baseline throttling" }
    storage-low      = { metric = "FreeStorageSpace", op = "LessThanThreshold", threshold = 3 * 1024 * 1024 * 1024, periods = 1, why = "free storage < 3 GB" }
    connections-high = { metric = "DatabaseConnections", op = "GreaterThanThreshold", threshold = 120, periods = 1, why = "connections > 120 of ~180" }
  }
}

resource "aws_cloudwatch_metric_alarm" "postgres" {
  for_each = local.postgres_alarms

  alarm_name          = "${aws_db_instance.postgres.identifier}-${each.key}"
  comparison_operator = each.value.op
  evaluation_periods  = each.value.periods
  metric_name         = each.value.metric
  namespace           = "AWS/RDS"
  period              = 300
  statistic           = "Average"
  threshold           = each.value.threshold
  treat_missing_data  = "notBreaching"
  alarm_description   = "RDS PostgreSQL ${each.value.why}"

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.postgres.identifier
  }

  alarm_actions = local.alarm_actions
  ok_actions    = local.alarm_actions
}

# ── Notifications ────────────────────────────────────────────────
# One topic for every alarm, email-subscribed from the GitHub secret ALARM_EMAIL (the
# address stays out of this public repo). AWS mails a confirmation link first; nothing is
# delivered until it is clicked. An existing topic (alarm_sns_topic_arn) takes precedence.
resource "aws_sns_topic" "alarms" {
  count = var.alarm_email != "" && var.alarm_sns_topic_arn == "" ? 1 : 0
  name  = "${local.name_prefix}-alarms"
}

resource "aws_sns_topic_subscription" "alarm_email" {
  count     = length(aws_sns_topic.alarms)
  topic_arn = aws_sns_topic.alarms[0].arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  alarm_topic_arn = var.alarm_sns_topic_arn != "" ? var.alarm_sns_topic_arn : try(aws_sns_topic.alarms[0].arn, "")
  alarm_actions   = local.alarm_topic_arn != "" ? [local.alarm_topic_arn] : []
}
