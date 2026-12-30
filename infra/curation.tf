# ── curation Lambda (spec-C: categories) ───────────────────────────
# Owns user-overlay routes for curation (spec-C now; spec-D/E will append).
# Own least-privilege role: module.role_curation (lambda_roles.tf).

resource "aws_lambda_function" "curation" {
  function_name = local.curation_lambda_name
  publish       = true # versions behind the live alias (lambda_aliases.tf)
  role          = module.role_curation.arn
  runtime       = "python3.12"
  handler       = "collector.curation_handler.lambda_handler"
  filename      = local.lambda_zip_file
  timeout       = var.curation_lambda_timeout_seconds
  memory_size   = var.curation_lambda_memory_mb

  source_code_hash = filebase64sha256(local.lambda_zip_file)

  environment {
    variables = merge(local.db_env, {
      AURORA_DATABASE                           = var.aurora_database_name
      LABEL_ENRICHMENT_QUEUE_URL                = aws_sqs_queue.label_enrichment.url
      ARTIST_ENRICHMENT_QUEUE_URL               = aws_sqs_queue.artist_enrichment.url
      VENDOR_MATCH_QUEUE_URL                    = aws_sqs_queue.vendor_match.url
      AUTO_ENRICH_DISPATCH_QUEUE_URL            = aws_sqs_queue.auto_enrich_dispatch.url
      COMMENT_COLLECT_QUEUE_URL                 = aws_sqs_queue.comments_collect.url
      ML_JOBS_QUEUE_URL                         = aws_sqs_queue.ml_jobs.url
      RAW_BUCKET_NAME                           = aws_s3_bucket.raw.bucket
      RAW_PREFIX                                = var.raw_prefix
      KMS_USER_TOKENS_KEY_ARN                   = aws_kms_key.user_tokens.arn
      SPOTIFY_OAUTH_CLIENT_ID_SSM_PARAMETER     = var.spotify_client_id_ssm_parameter
      SPOTIFY_OAUTH_CLIENT_SECRET_SSM_PARAMETER = var.spotify_client_secret_ssm_parameter
      SPOTIFY_OAUTH_REDIRECT_URI                = coalesce(var.spotify_oauth_redirect_uri, "https://${aws_cloudfront_distribution.frontend.domain_name}/auth/return")
      YTMUSIC_OAUTH_CLIENT_ID_SSM_PARAMETER     = var.ytmusic_client_id_ssm_parameter
      YTMUSIC_OAUTH_CLIENT_SECRET_SSM_PARAMETER = var.ytmusic_client_secret_ssm_parameter
      PUBLIC_PAGE_BUCKET                        = aws_s3_bucket.public_page.bucket
      PUBLIC_PAGE_DISTRIBUTION_ID               = aws_cloudfront_distribution.public_page.id
      PUBLIC_PAGE_URL                           = local.public_page_url
      LOG_LEVEL                                 = "INFO"
    })
  }

  depends_on = [aws_cloudwatch_log_group.curation]
}

resource "aws_lambda_permission" "curation_apigw" {
  statement_id  = "AllowExecutionFromApiGatewayCuration"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.curation.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.collector.execution_arn}/*/*"
}

resource "aws_apigatewayv2_integration" "curation" {
  api_id                 = aws_apigatewayv2_api.collector.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_alias.live["curation"].invoke_arn
  payload_format_version = "2.0"

  # The alias permission must exist before API Gateway calls the alias.
  depends_on = [aws_lambda_permission.api_live]
}

# ── Routes (all JWT-gated) ──────────────────────────────────────────

locals {
  curation_routes = [
    "POST /styles/{style_id}/categories",
    "GET /styles/{style_id}/categories",
    "PUT /styles/{style_id}/categories/order",
    "GET /categories",
    "GET /categories/{id}",
    "PATCH /categories/{id}",
    "DELETE /categories/{id}",
    "GET /categories/{id}/tracks",
    "POST /categories/{id}/tracks",
    "DELETE /categories/{id}/tracks/{track_id}",
  ]
}

resource "aws_apigatewayv2_route" "curation" {
  for_each = toset(local.curation_routes)

  api_id    = aws_apigatewayv2_api.collector.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.curation.id}"

  authorization_type = "CUSTOM"
  authorizer_id      = aws_apigatewayv2_authorizer.jwt.id
}
