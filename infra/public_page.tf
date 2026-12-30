# The public page (ADR-0033): static files written by the curation Lambda, served by
# their own distribution. Not the SPA's: that one rewrites unknown paths to the app and
# sends many prefixes to the API.

locals {
  public_page_dns = var.public_page_domain == "" ? 0 : 1
  public_page_hosts = var.public_page_domain == "" ? [] : [
    var.public_page_domain, "www.${var.public_page_domain}",
  ]
  public_page_validation = {
    for o in flatten(aws_acm_certificate.public_page[*].domain_validation_options) :
    o.domain_name => o
  }
  public_page_url = "https://${coalesce(var.public_page_domain, aws_cloudfront_distribution.public_page.domain_name)}"
}

resource "aws_s3_bucket" "public_page" {
  bucket        = "${local.name_prefix}-public-page"
  force_destroy = true # one button rebuilds everything
}

resource "aws_s3_bucket_public_access_block" "public_page" {
  bucket                  = aws_s3_bucket.public_page.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "public_page" {
  bucket = aws_s3_bucket.public_page.id

  rule {
    id     = "drop-previews"
    status = "Enabled"
    filter {
      prefix = "_preview/"
    }
    expiration {
      days = 1
    }
  }
}

resource "aws_s3_bucket_policy" "public_page" {
  bucket = aws_s3_bucket.public_page.id
  policy = data.aws_iam_policy_document.public_page_bucket.json
}

data "aws_iam_policy_document" "public_page_bucket" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.public_page.arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.public_page.arn]
    }
  }
}

resource "aws_cloudfront_origin_access_control" "public_page" {
  name                              = "${local.name_prefix}-public-page"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_function" "public_page_router" {
  name    = "${local.name_prefix}-public-page-router"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = file("${path.module}/functions/public_page_router.js")
}

resource "aws_cloudfront_response_headers_policy" "public_page" {
  name = "${local.name_prefix}-public-page"

  security_headers_config {
    content_security_policy {
      override = true
      # The same as CSP in scripts/preview_public_page.py, which the browser tests run under.
      content_security_policy = join("; ", [
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "font-src 'self'",
        "connect-src 'self'",
        "frame-src https://www.youtube-nocookie.com",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
      ])
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = true
      override                   = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin" # without a referrer YouTube refuses to play
      override        = true
    }
  }
}

resource "aws_cloudfront_distribution" "public_page" {
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "${local.name_prefix} public page"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"
  aliases             = local.public_page_hosts

  origin {
    origin_id                = "s3-public-page"
    domain_name              = aws_s3_bucket.public_page.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.public_page.id
  }

  default_cache_behavior {
    target_origin_id           = "s3-public-page"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6" # CachingOptimized: follows Cache-Control
    response_headers_policy_id = aws_cloudfront_response_headers_policy.public_page.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.public_page_router.arn
    }
  }

  dynamic "custom_error_response" {
    for_each = [403, 404] # S3 answers 403 for a missing key when the caller can't list
    content {
      error_code            = custom_error_response.value
      response_code         = 404
      response_page_path    = "/404.html"
      error_caching_min_ttl = 10
    }
  }

  viewer_certificate {
    # Without a domain: the default certificate, which forces TLSv1 (see frontend.tf).
    cloudfront_default_certificate = var.public_page_domain == ""
    acm_certificate_arn            = one(aws_acm_certificate_validation.public_page[*].certificate_arn)
    ssl_support_method             = var.public_page_domain == "" ? null : "sni-only"
    minimum_protocol_version       = var.public_page_domain == "" ? "TLSv1" : "TLSv1.2_2021"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
}

# ── Own domain: only with var.public_page_domain. Buying it in Route 53 made the zone. ──

data "aws_route53_zone" "public_page" {
  count = local.public_page_dns
  name  = var.public_page_domain
}

resource "aws_acm_certificate" "public_page" {
  count                     = local.public_page_dns
  domain_name               = var.public_page_domain
  subject_alternative_names = ["www.${var.public_page_domain}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "public_page_validation" {
  # Not the certificate's own list: its keys are unknown until it exists, and the plan fails.
  for_each = toset(local.public_page_hosts)

  zone_id         = data.aws_route53_zone.public_page[0].zone_id
  name            = local.public_page_validation[each.key].resource_record_name
  type            = local.public_page_validation[each.key].resource_record_type
  records         = [local.public_page_validation[each.key].resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "public_page" {
  count                   = local.public_page_dns
  certificate_arn         = aws_acm_certificate.public_page[0].arn
  validation_record_fqdns = [for r in aws_route53_record.public_page_validation : r.fqdn]
}

resource "aws_route53_record" "public_page" {
  for_each = {
    for pair in setproduct(local.public_page_hosts, ["A", "AAAA"]) :
    "${pair[0]} ${pair[1]}" => { host = pair[0], type = pair[1] }
  }

  zone_id = data.aws_route53_zone.public_page[0].zone_id
  name    = each.value.host
  type    = each.value.type

  alias {
    name                   = aws_cloudfront_distribution.public_page.domain_name
    zone_id                = aws_cloudfront_distribution.public_page.hosted_zone_id
    evaluate_target_health = false
  }
}
