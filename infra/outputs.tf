output "api_endpoint" {
  description = "Base URL for API Gateway HTTP API"
  value       = aws_apigatewayv2_stage.default.invoke_url
}

output "collect_route" {
  description = "Collection endpoint"
  value       = "${aws_apigatewayv2_stage.default.invoke_url}/collect_bp_releases"
}

output "run_status_route" {
  description = "Run status endpoint template"
  value       = "${aws_apigatewayv2_stage.default.invoke_url}/runs/{run_id}"
}

output "raw_bucket_name" {
  description = "S3 bucket that stores raw Beatport snapshots"
  value       = aws_s3_bucket.raw.bucket
}

output "lambda_function_name" {
  description = "Collector Lambda function name"
  value       = aws_lambda_function.collector.function_name
}

output "canonicalization_worker_lambda_function_name" {
  description = "Canonicalization worker Lambda function name"
  value       = aws_lambda_function.canonicalization_worker.function_name
}

output "migration_lambda_function_name" {
  description = "Database migration Lambda function name"
  value       = aws_lambda_function.db_migration.function_name
}

output "spotify_search_worker_lambda_function_name" {
  description = "Spotify search worker Lambda function name"
  value       = aws_lambda_function.spotify_search_worker.function_name
}

output "vendor_match_worker_lambda_function_name" {
  description = "Vendor match worker Lambda function name"
  value       = aws_lambda_function.vendor_match_worker.function_name
}

output "vendor_match_queue_url" {
  description = "SQS queue URL for vendor match tasks"
  value       = aws_sqs_queue.vendor_match.url
}

output "canonicalization_queue_url" {
  description = "SQS queue URL for canonicalization tasks"
  value       = aws_sqs_queue.canonicalization.url
}

output "aurora_cluster_arn" {
  description = "Aurora cluster ARN used by Data API"
  value       = aws_rds_cluster.aurora.arn
}

output "aurora_cluster_identifier" {
  description = "Aurora cluster identifier"
  value       = aws_rds_cluster.aurora.cluster_identifier
}

output "aurora_database_name" {
  description = "Aurora database name"
  value       = var.aurora_database_name
}

output "aurora_secret_arn" {
  description = "Secrets Manager ARN with Aurora master credentials"
  value       = try(aws_rds_cluster.aurora.master_user_secret[0].secret_arn, null)
}

output "aurora_writer_endpoint" {
  description = "Aurora writer endpoint for direct SQL migrations"
  value       = aws_rds_cluster.aurora.endpoint
}

output "postgres_address" {
  description = "RDS PostgreSQL endpoint address (DB_HOST)"
  value       = aws_db_instance.postgres.address
}

output "postgres_resource_id" {
  description = "RDS PostgreSQL resource id, the rds-db:connect ARN segment"
  value       = aws_db_instance.postgres.resource_id
}

output "postgres_master_secret_arn" {
  description = "Secrets Manager ARN with the RDS PostgreSQL master credentials"
  value       = try(aws_db_instance.postgres.master_user_secret[0].secret_arn, "")
}

output "frontend_url" {
  description = "CloudFront URL for the SPA"
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

output "frontend_bucket" {
  description = "S3 bucket holding the SPA bundle"
  value       = aws_s3_bucket.frontend.bucket
}

output "frontend_distribution_id" {
  description = "CloudFront distribution ID for invalidation"
  value       = aws_cloudfront_distribution.frontend.id
}

output "label_enricher_worker_lambda_function_name" {
  description = "Name of the label-enrichment worker Lambda."
  value       = aws_lambda_function.label_enricher_worker.function_name
}

output "label_enrichment_queue_url" {
  description = "URL of the label-enrichment SQS queue."
  value       = aws_sqs_queue.label_enrichment.url
}

output "artist_enricher_worker_lambda_function_name" {
  description = "Name of the artist-enrichment worker Lambda."
  value       = aws_lambda_function.artist_enricher_worker.function_name
}

output "artist_enrichment_queue_url" {
  description = "URL of the artist-enrichment SQS queue."
  value       = aws_sqs_queue.artist_enrichment.url
}

output "analytics_lake_bucket" {
  value = aws_s3_bucket.analytics_lake.bucket
}

output "telemetry_lambda_name" {
  value = aws_lambda_function.telemetry.function_name
}


output "backfill_state_machine_arn" {
  description = "Backfill state machine (docs/ops/backfill.md)."
  value       = aws_sfn_state_machine.backfill.arn
}

output "transform_state_machine_arn" {
  description = "Nightly dbt build state machine (docs/data/lakehouse.md)."
  value       = aws_sfn_state_machine.transform.arn
}

output "gha_plan_role_arn" {
  description = "Read-only role for terraform plan in pull requests (GitHub secret AWS_PLAN_ROLE_ARN)"
  value       = aws_iam_role.gha_plan.arn
}
