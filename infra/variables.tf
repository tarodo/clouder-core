variable "project" {
  description = "Project name prefix for AWS resources"
  type        = string
  default     = "clouder"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "prod"
}

variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "raw_prefix" {
  description = "S3 key prefix for raw Beatport data"
  type        = string
  default     = "raw/bp/releases"
}

variable "beatport_api_base_url" {
  description = "Beatport API base URL"
  type        = string
  default     = "https://api.beatport.com/v4/catalog"
}

variable "lambda_timeout_seconds" {
  description = "Collector Lambda timeout in seconds"
  type        = number
  default     = 120
}

variable "lambda_memory_mb" {
  description = "Collector Lambda memory size in MB"
  type        = number
  default     = 1024
}

variable "log_retention_days" {
  description = "CloudWatch log retention period"
  type        = number
  default     = 30
}

variable "lambda_zip_path" {
  description = "Path to packaged Lambda ZIP, relative to repository root"
  type        = string
  default     = "dist/collector.zip"
}

variable "raw_bucket_name" {
  description = "Optional explicit S3 bucket name. If empty, a generated name is used"
  type        = string
  default     = ""
}

variable "canonicalization_enabled" {
  description = "Enable enqueueing canonicalization messages from the API lambda"
  type        = bool
  default     = false
}

variable "canonicalization_queue_visibility_timeout_seconds" {
  description = "Visibility timeout for canonicalization queue (effective value is max(this, worker lambda timeout))"
  type        = number
  default     = 180
}

variable "canonicalization_queue_retention_seconds" {
  description = "Message retention for canonicalization queue"
  type        = number
  default     = 1209600
}

variable "canonicalization_batch_size" {
  description = "SQS batch size for canonicalization worker lambda"
  type        = number
  default     = 1
}

variable "canonicalization_max_concurrency" {
  description = "Most canonicalization workers running at once (SQS event-source maximum_concurrency, 2-1000). Part of the worker budget under the account concurrency quota (infra/concurrency.tf)."
  type        = number
  default     = 2

  validation {
    condition     = var.canonicalization_max_concurrency >= 2 && var.canonicalization_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "canonicalization_worker_lambda_timeout_seconds" {
  description = "Canonicalization worker Lambda timeout in seconds"
  type        = number
  default     = 900
}

variable "canonicalization_worker_lambda_memory_mb" {
  description = "Canonicalization worker Lambda memory size in MB"
  type        = number
  default     = 1024
}

variable "migration_lambda_timeout_seconds" {
  description = "DB migration Lambda timeout in seconds"
  type        = number
  default     = 900
}

variable "migration_lambda_memory_mb" {
  description = "DB migration Lambda memory size in MB"
  type        = number
  default     = 1024
}

variable "aurora_database_name" {
  description = "Initial Aurora PostgreSQL database name"
  type        = string
  default     = "clouder"
}

variable "openai_max_tool_calls" {
  description = "Soft cap on OpenAI web_search calls per enrichment run (cap-2 test 2026-07-18; measured: cap 3 -> avg 3.5-3.7 searches)"
  type        = number
  default     = 2
}

variable "aurora_engine_version" {
  description = "Aurora PostgreSQL engine version of a new cluster; AWS applies minor upgrades (rds.tf ignores the drift)"
  type        = string
  default     = "16.13"
}

variable "aurora_master_username" {
  description = "Master username for Aurora PostgreSQL"
  type        = string
  default     = "clouder_admin"
}

variable "aurora_serverless_min_acu" {
  description = "Aurora Serverless v2 min ACU. 0 = auto-pause after aurora_auto_pause_seconds (cold-start 503 risk through API Gateway; see ADR-0014). 0.5 = always warm."
  type        = number
  default     = 0
}

variable "aurora_serverless_max_acu" {
  description = "Aurora Serverless v2 max ACU"
  type        = number
  default     = 2
}

variable "aurora_auto_pause_seconds" {
  description = "Aurora Serverless v2 seconds until auto pause. Only effective when aurora_serverless_min_acu = 0; ignored otherwise."
  type        = number
  default     = 300
}

variable "vpc_cidr" {
  description = "CIDR for VPC used by Aurora"
  type        = string
  default     = "10.60.0.0/16"
}

variable "private_subnet_a_cidr" {
  description = "CIDR for first subnet used by Aurora"
  type        = string
  default     = "10.60.1.0/24"
}

variable "private_subnet_b_cidr" {
  description = "CIDR for second subnet used by Aurora"
  type        = string
  default     = "10.60.2.0/24"
}

variable "public_subnet_a_cidr" {
  description = "CIDR for the first public subnet of RDS PostgreSQL (the AZ of the first private one)"
  type        = string
  default     = "10.60.101.0/24"
}

variable "public_subnet_b_cidr" {
  description = "CIDR for the second public subnet of RDS PostgreSQL (the AZ of the second private one)"
  type        = string
  default     = "10.60.102.0/24"
}

variable "db_backend" {
  description = "Database of the runtime Lambdas: data_api (Aurora through the RDS Data API) or postgres (RDS PostgreSQL through PgClient). ADR-0032."
  type        = string
  default     = "data_api"

  validation {
    condition     = contains(["data_api", "postgres"], var.db_backend)
    error_message = "db_backend must be either 'data_api' or 'postgres'."
  }
}

variable "app_db_user" {
  description = "PostgreSQL role the runtime Lambdas connect as on RDS PostgreSQL (IAM auth). Must have rds_iam granted."
  type        = string
  default     = "clouder_app"
}

variable "enable_secretsmanager_vpc_endpoint" {
  description = "Create a temporary VPC interface endpoint for Secrets Manager (needed only during DB migrations in private subnets)"
  type        = bool
  default     = false
}

# ── Spotify Search ────────────────────────────────────────────────

variable "spotify_search_enabled" {
  description = "Enable Spotify ISRC search after canonicalization"
  type        = bool
  default     = false
}

variable "spotify_credentials_secret_arn" {
  description = "Secrets Manager ARN for Spotify credentials (SecretString is JSON: {client_id, client_secret}). Empty when SSM is used."
  type        = string
  default     = ""

  validation {
    condition     = var.spotify_credentials_secret_arn == "" || can(regex("^arn:aws:secretsmanager:", var.spotify_credentials_secret_arn))
    error_message = "spotify_credentials_secret_arn must be empty or a valid Secrets Manager ARN."
  }
}

variable "spotify_raw_prefix" {
  description = "S3 key prefix for raw Spotify search results"
  type        = string
  default     = "raw/sp/tracks"
}

variable "spotify_search_worker_lambda_timeout_seconds" {
  description = "Spotify search worker Lambda timeout in seconds"
  type        = number
  default     = 900
}

variable "spotify_search_worker_lambda_memory_mb" {
  description = "Spotify search worker Lambda memory size in MB"
  type        = number
  default     = 512
}

variable "spotify_search_max_concurrency" {
  description = "Most Spotify search workers draining the queue at once (the SQS trigger allows 2 at least)."
  type        = number
  default     = 2

  validation {
    condition     = var.spotify_search_max_concurrency >= 2 && var.spotify_search_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "spotify_min_request_interval_ms" {
  description = "Pause between Spotify API calls in one search worker; with 2 workers, 650 ms keeps the total near 3 requests a second."
  type        = number
  default     = 650
}

variable "spotify_search_batch_size" {
  description = "SQS batch size for Spotify search worker lambda"
  type        = number
  default     = 1
}

variable "spotify_search_worker_reserved_concurrency" {
  description = "Reserved concurrent executions for spotify_search_worker. Caps parallel Spotify Web API calls (Client Credentials search endpoint ~3.3 RPS). Shares the Spotify token bucket with vendor_match_worker — keep combined parallelism ≤ 5. Only applied when var.enable_lambda_reserved_concurrency = true."
  type        = number
  default     = 3
}

variable "spotify_search_queue_visibility_timeout_seconds" {
  description = "Visibility timeout for Spotify search queue"
  type        = number
  default     = 960
}

variable "spotify_search_queue_retention_seconds" {
  description = "Message retention for Spotify search queue"
  type        = number
  default     = 1209600
}

variable "youtube_search_max_concurrency" {
  description = "Most YouTube search workers at once (AWS minimum 2). Each keeps youtube_search_min_interval_ms between its requests, so the worst case is twice that rate."
  type        = number
  default     = 2

  validation {
    condition     = var.youtube_search_max_concurrency >= 2 && var.youtube_search_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "youtube_search_min_interval_ms" {
  description = "Pause between ytmusicapi requests of the one YouTube search worker (2000 = 0.5 req/s)."
  type        = number
  default     = 2000
}

variable "youtube_search_ban_seconds" {
  description = "How long the YouTube search waits after a 429/403/bot gate."
  type        = number
  default     = 3600
}

variable "youtube_search_batch_size" {
  description = "Tracks each YouTube search run (hourly) takes, newest releases first (~13 min at the 2 s pace; the 15-min Lambda timeout caps it)."
  type        = number
  default     = 250
}

variable "alarm_sns_topic_arn" {
  description = "Existing SNS topic ARN for every alarm. Empty = the topic created for alarm_email, if set."
  type        = string
  default     = ""
}

variable "alarm_email" {
  description = "Email subscribed to the alarm topic (GitHub secret ALARM_EMAIL). Empty = no topic, alarms notify no one."
  type        = string
  default     = ""
  sensitive   = true
}

variable "spotify_client_id_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) holding the Spotify client_id."
  type        = string
  default     = ""
}

variable "spotify_client_secret_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) holding the Spotify client_secret."
  type        = string
  default     = ""
}

variable "ytmusic_client_id_ssm_parameter" {
  type        = string
  description = "SSM parameter name holding the YouTube Music (Google TV-device) OAuth client_id."
  default     = "/clouder/ytmusic/client_id"
}

variable "ytmusic_client_secret_ssm_parameter" {
  type        = string
  description = "SSM parameter name holding the YouTube Music OAuth client_secret."
  default     = "/clouder/ytmusic/client_secret"
}

# ── Vendor Match ──────────────────────────────────────────────────

variable "vendor_match_enabled" {
  description = "Enable the vendor match worker (per-track Spotify/YTM/Deezer/Apple/Tidal resolution)"
  type        = bool
  default     = false
}

variable "vendor_match_worker_lambda_timeout_seconds" {
  description = "Vendor match worker Lambda timeout in seconds"
  type        = number
  default     = 120
}

variable "vendor_match_worker_lambda_memory_mb" {
  description = "Vendor match worker Lambda memory size in MB"
  type        = number
  default     = 512
}

variable "vendor_match_batch_size" {
  description = "SQS batch size for vendor match worker lambda"
  type        = number
  default     = 1
}

variable "vendor_match_max_concurrency" {
  description = "Most vendor-match workers running at once (SQS event-source maximum_concurrency, 2-1000). Part of the worker budget under the account concurrency quota (infra/concurrency.tf)."
  type        = number
  default     = 2

  validation {
    condition     = var.vendor_match_max_concurrency >= 2 && var.vendor_match_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "vendor_match_worker_reserved_concurrency" {
  description = "Reserved concurrent executions for vendor_match_worker. Caps parallel Spotify lookups during fuzzy matching. Shares the Spotify token bucket with spotify_search_worker — keep combined parallelism ≤ 5. Only applied when var.enable_lambda_reserved_concurrency = true."
  type        = number
  default     = 2
}

variable "enable_lambda_reserved_concurrency" {
  description = "Apply per-Lambda reserved_concurrent_executions to Spotify workers. Disable when the AWS account ConcurrentExecutions quota is too low (sum of reserved values must leave ≥10 unreserved). Default false because new accounts ship with quota 10. Raise the quota via Service Quotas (L-B99A9384, target ≥ 17) before flipping this on."
  type        = bool
  default     = false
}

variable "vendor_match_queue_visibility_timeout_seconds" {
  description = "Visibility timeout for vendor match queue (effective value is max(this, worker lambda timeout))"
  type        = number
  default     = 180
}

variable "vendor_match_queue_retention_seconds" {
  description = "Message retention for vendor match queue"
  type        = number
  default     = 1209600
}

variable "vendor_match_max_receive_count" {
  description = "Max receive count before a vendor match message goes to DLQ"
  type        = number
  default     = 5
}

variable "vendor_match_vendors_enabled" {
  description = "Comma-separated list of vendors enabled for the vendor_match worker"
  type        = string
  default     = "ytmusic"
}

variable "fuzzy_match_threshold" {
  description = "Minimum fuzzy score to accept a metadata match (0..1)"
  type        = number
  default     = 0.92
}

variable "fuzzy_duration_tolerance_ms" {
  description = "Duration mismatch tolerance in ms for fuzzy match duration_ok flag"
  type        = number
  default     = 3000
}

variable "migration_db_user" {
  description = "PostgreSQL role name used by the migration Lambda when AURORA_AUTH_MODE=iam. Must have rds_iam granted."
  type        = string
  default     = "clouder_migrator"
}

variable "migration_aurora_auth_mode" {
  description = "Auth mode for the migration Lambda: 'password' (default, reads AURORA_SECRET_ARN from Secrets Manager) or 'iam' (generates an RDS IAM token)."
  type        = string
  default     = "password"

  validation {
    condition     = contains(["password", "iam"], var.migration_aurora_auth_mode)
    error_message = "migration_aurora_auth_mode must be either 'password' or 'iam'."
  }
}

# ── Spec-A user auth ───────────────────────────────────────────────

variable "admin_spotify_ids" {
  description = "Comma-separated list of Spotify user IDs that get is_admin=true on login"
  type        = string
  default     = ""
}

variable "spotify_oauth_redirect_uri" {
  description = "Full URL Spotify redirects to after consent (must be registered in the Spotify Developer Dashboard). Leave empty to derive from the CloudFront distribution domain (https://<cf-domain>/auth/return)."
  type        = string
  default     = ""
}

variable "jwt_signing_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) holding the HS256 secret for JWTs"
  type        = string
  default     = "/clouder/auth/jwt_signing_key"
}

variable "allowed_frontend_redirects" {
  description = "Comma-separated allow-list of relative redirect_uri paths accepted by /auth/login"
  type        = string
  default     = "/"
}

variable "jwt_access_token_ttl_seconds" {
  description = "Access-token TTL"
  type        = number
  default     = 1800
}

variable "jwt_refresh_token_ttl_seconds" {
  description = "Refresh-token TTL"
  type        = number
  default     = 604800
}

variable "auth_handler_lambda_timeout_seconds" {
  description = "Auth Lambda timeout (seconds)"
  type        = number
  default     = 30
}

variable "auth_handler_lambda_memory_mb" {
  description = "Auth Lambda memory size in MB"
  type        = number
  default     = 1024
}

variable "auth_authorizer_lambda_timeout_seconds" {
  description = "Authorizer Lambda timeout (seconds)"
  type        = number
  default     = 5
}

variable "auth_authorizer_lambda_memory_mb" {
  description = "Authorizer Lambda memory size in MB"
  type        = number
  default     = 1024
}

variable "analysis_token_sha256_ssm_parameter" {
  description = "SSM parameter holding the hex SHA-256 of the analyzer's service token; written by the owner, not Terraform."
  type        = string
  default     = "/clouder/auth/analysis_service_token_sha256"
}

variable "auth_authorizer_cache_ttl_seconds" {
  description = "API Gateway authorizer result-cache TTL (seconds)"
  type        = number
  default     = 900
}

variable "curation_lambda_timeout_seconds" {
  type        = number
  default     = 30
  description = "Curation Lambda timeout (seconds)"
}

variable "curation_lambda_memory_mb" {
  type        = number
  default     = 1024
  description = "Curation Lambda memory size (MB)"
}

variable "cors_allowed_origins" {
  description = "CORS origins for API Gateway. An empty list disables CORS."
  type        = list(string)
  default     = []
}

variable "label_enrichment_queue_visibility_timeout_seconds" {
  description = "SQS visibility timeout in seconds (worker timeout + buffer)."
  type        = number
  default     = 1000
}

variable "label_enrichment_queue_retention_seconds" {
  description = "SQS message retention in seconds."
  type        = number
  default     = 345600
}

variable "label_enrichment_queue_max_receive_count" {
  description = "SQS receives before message moves to DLQ."
  type        = number
  default     = 3
}

variable "label_enrichment_worker_lambda_timeout_seconds" {
  description = "Lambda timeout. Default 900s (15min) — single label, ThreadPool inside, vendor latency budget."
  type        = number
  default     = 900
}

variable "label_enrichment_worker_lambda_memory_mb" {
  description = "Lambda memory MB."
  type        = number
  default     = 1024
}

variable "label_enrichment_worker_reserved_concurrency" {
  description = "Max parallel Lambda invocations. Caps cross-label parallelism."
  type        = number
  default     = 10
}

variable "label_enrichment_batch_size" {
  description = "SQS batch size. Keep at 1 — one label per invocation, ThreadPool fans out vendors."
  type        = number
  default     = 1
}

variable "label_enrichment_worker_max_concurrency" {
  description = "SQS event-source maximum_concurrency for the label-enrichment worker (range 2-1000). Caps the worker's SQS-driven parallelism WITHOUT reserving from the account pool, so it works on the low new-account ConcurrentExecutions quota (10). Leaves headroom for interactive Lambdas (auth/api). Raise once the account quota is increased."
  type        = number
  default     = 8

  validation {
    condition     = var.label_enrichment_worker_max_concurrency >= 2 && var.label_enrichment_worker_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "artist_enrichment_queue_visibility_timeout_seconds" {
  description = "SQS visibility timeout in seconds (worker timeout + buffer)."
  type        = number
  default     = 1000
}

variable "artist_enrichment_queue_retention_seconds" {
  description = "SQS message retention in seconds."
  type        = number
  default     = 345600
}

variable "artist_enrichment_queue_max_receive_count" {
  description = "SQS receives before message moves to DLQ."
  type        = number
  default     = 3
}

variable "artist_enrichment_worker_lambda_timeout_seconds" {
  description = "Lambda timeout. Default 900s (15min) — single artist, ThreadPool inside, vendor latency budget."
  type        = number
  default     = 900
}

variable "artist_enrichment_worker_lambda_memory_mb" {
  description = "Lambda memory MB."
  type        = number
  default     = 1024
}

variable "artist_enrichment_worker_reserved_concurrency" {
  description = "Max parallel Lambda invocations. Caps cross-artist parallelism."
  type        = number
  default     = 10
}

variable "artist_enrichment_batch_size" {
  description = "SQS batch size. Keep at 1 — one artist per invocation, ThreadPool fans out vendors."
  type        = number
  default     = 1
}

variable "artist_enrichment_worker_max_concurrency" {
  description = "SQS event-source maximum_concurrency for the artist-enrichment worker (range 2-1000). Caps the worker's SQS-driven parallelism WITHOUT reserving from the account pool, so it works on the low new-account ConcurrentExecutions quota (10). Leaves headroom for interactive Lambdas (auth/api). Raise once the account quota is increased."
  type        = number
  default     = 8

  validation {
    condition     = var.artist_enrichment_worker_max_concurrency >= 2 && var.artist_enrichment_worker_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "gemini_api_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) for the Gemini API key."
  type        = string
  default     = ""
}

variable "youtube_api_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) for the YouTube Data API key (comments-collect worker)."
  type        = string
  default     = ""
}

variable "openai_api_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) for the OpenAI API key."
  type        = string
  default     = ""
}

variable "tavily_api_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) for the Tavily API key."
  type        = string
  default     = ""
}

variable "deepseek_api_key_ssm_parameter" {
  description = "SSM Parameter Store name (SecureString) for the DeepSeek API key."
  type        = string
  default     = ""
}

variable "ai_flag_confidence_threshold" {
  description = "Minimum merged.confidence required to project ai_content onto is_ai_suspected."
  type        = number
  default     = 0.5
}

variable "auto_enrich_dispatch_queue_visibility_timeout_seconds" {
  description = "SQS visibility timeout for the auto-enrich-dispatch queue. Effective value is max() with the worker timeout so a message can't reappear mid-fan-out."
  type        = number
  default     = 360
}

variable "auto_enrich_dispatch_queue_retention_seconds" {
  description = "Message retention for the auto-enrich-dispatch queue (and its DLQ). 1 day is plenty for a best-effort block-level fan-out trigger."
  type        = number
  default     = 86400
}

variable "auto_enrich_dispatch_queue_max_receive_count" {
  description = "Receives before a dispatch message is redriven to the DLQ. Only unparseable messages reach the cap — the fan-out itself is best-effort."
  type        = number
  default     = 3
}

variable "auto_enrich_dispatch_worker_lambda_timeout_seconds" {
  description = "Timeout for the auto-enrich-dispatch worker. Generous (vs the 29s API-GW limit that timed out the inline fan-out) so a large block's label+artist dispatch always completes off the request path."
  type        = number
  default     = 300
}

variable "auto_enrich_dispatch_worker_lambda_memory_mb" {
  description = "Memory for the auto-enrich-dispatch worker Lambda."
  type        = number
  default     = 512
}

variable "auto_enrich_dispatch_batch_size" {
  description = "SQS batch size for the dispatch worker. Keep at 1 so a partial-batch retry can't re-dispatch already-processed blocks."
  type        = number
  default     = 1
}

variable "auto_enrich_dispatch_worker_max_concurrency" {
  description = "SQS event-source maximum_concurrency for the auto-enrich-dispatch worker (range 2-1000). Caps SQS-driven parallelism WITHOUT reserving from the account pool. Low default — block finalizes are infrequent."
  type        = number
  default     = 2

  validation {
    condition     = var.auto_enrich_dispatch_worker_max_concurrency >= 2 && var.auto_enrich_dispatch_worker_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "ml_jobs_queue_visibility_timeout_seconds" {
  description = "SQS visibility timeout for the ml-jobs queue (above the ML worker's 900 s timeout)."
  type        = number
  default     = 960
}

variable "ml_jobs_queue_retention_seconds" {
  description = "Message retention for the ml-jobs queue and its DLQ: 14 days, the SQS maximum, so scoring requests wait for the worker."
  type        = number
  default     = 1209600
}

variable "ml_jobs_queue_max_receive_count" {
  description = "Receives before an ml-jobs message is redriven to the DLQ."
  type        = number
  default     = 3
}

variable "ml_worker_max_concurrency" {
  description = "SQS event-source maximum_concurrency for the ML worker (range 2-1000). Each run takes up to 3008 MB (the account cap) for up to 15 min; retrains are rare."
  type        = number
  default     = 2

  validation {
    condition     = var.ml_worker_max_concurrency >= 2 && var.ml_worker_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "comments_collect_queue_visibility_timeout_seconds" {
  description = "SQS visibility timeout in seconds (worker timeout + buffer)."
  type        = number
  default     = 120
}

variable "comments_collect_queue_retention_seconds" {
  description = "SQS message retention in seconds."
  type        = number
  default     = 1209600
}

variable "comments_collect_queue_max_receive_count" {
  description = "SQS receives before message moves to DLQ."
  type        = number
  default     = 3
}

variable "comments_collect_worker_lambda_timeout_seconds" {
  description = "Lambda timeout for the comments-collect worker."
  type        = number
  default     = 60
}

variable "comments_collect_worker_lambda_memory_mb" {
  description = "Comments-collect worker Lambda memory size in MB."
  type        = number
  default     = 512
}

variable "comments_collect_batch_size" {
  description = "SQS batch size for the comments-collect worker lambda."
  type        = number
  default     = 1
}

variable "comments_collect_max_concurrency" {
  description = "Most comments-collect workers running at once (SQS event-source maximum_concurrency, 2-1000). A block finalize enqueues one job per track. Part of the worker budget under the account concurrency quota (infra/concurrency.tf)."
  type        = number
  default     = 2

  validation {
    condition     = var.comments_collect_max_concurrency >= 2 && var.comments_collect_max_concurrency <= 1000
    error_message = "maximum_concurrency must be between 2 and 1000 (AWS SQS event-source limit)."
  }
}

variable "beatport_client_id" {
  description = "Beatport API v4 public OAuth client id for the auto-ingest login (GitHub secret BEATPORT_CLIENT_ID). Empty = the login fails at step client_id."
  type        = string
  default     = ""
}

variable "github_repository" {
  description = "owner/name of the GitHub repository whose pull requests may assume the plan role."
  type        = string
  default     = "tarodo/clouder-core"
}
