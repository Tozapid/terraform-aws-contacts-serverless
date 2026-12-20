# Where the demo is served from: a private bucket behind CloudFront. The same
# file is in demo/ of every module.
resource "aws_s3_bucket" "web" {
  #checkov:skip=CKV_AWS_145:SSE-S3 is enough for a public page.
  #checkov:skip=CKV_AWS_144:The page is in git. Cross-region replication is not needed.
  #checkov:skip=CKV2_AWS_62:This bucket only serves the page. Event notifications are not needed.
  #checkov:skip=CKV_AWS_18:The access logs of CloudFront (access-logs.tf) tell who reads the page.
  #checkov:skip=CKV_AWS_21:The page is in git; each apply uploads it again.
  bucket        = local.web_bucket
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    id     = "abort-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }
}

resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowCloudFrontRead"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.web.arn}/*"
      Condition = {
        StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.web.arn }
      }
    }]
  })
}

locals {
  content_types = {
    css  = "text/css; charset=utf-8"
    html = "text/html; charset=utf-8"
    js   = "text/javascript; charset=utf-8"
    json = "application/manifest+json"
    jpg  = "image/jpeg"
    mp4  = "video/mp4"
    png  = "image/png"
    svg  = "image/svg+xml"
    txt  = "text/plain; charset=utf-8"
    webp = "image/webp"
  }
}

# Every file of web/, with the index.html and config.js of the demo.
resource "aws_s3_object" "web" {
  for_each = toset([for file in fileset("${path.module}/../web", "*") : file if file != "index.html" && !endswith(file, ".tftpl")])

  bucket        = aws_s3_bucket.web.id
  key           = each.key
  source        = "${path.module}/../web/${each.key}"
  etag          = filemd5("${path.module}/../web/${each.key}")
  content_type  = local.content_types[regex("[^.]+$", each.key)]
  cache_control = "no-cache"
}

resource "aws_s3_object" "index" {
  bucket        = aws_s3_bucket.web.id
  key           = "index.html"
  content       = local.index_html
  content_type  = local.content_types["html"]
  cache_control = "no-cache"

  lifecycle {
    precondition {
      condition     = strcontains(local.index_html, "/demo/api.js") && strcontains(local.index_html, "/demo/kit.css") && !strcontains(local.index_html, "amazon-cognito")
      error_message = "web/index.html has changed: the demo no longer finds where its scripts go."
    }
  }
}

resource "aws_s3_object" "config" {
  bucket        = aws_s3_bucket.web.id
  key           = "config.js"
  content       = local.config_js
  content_type  = local.content_types["js"]
  cache_control = "no-cache"
}

resource "aws_s3_object" "demo" {
  for_each = fileset("${path.module}/web", "*")

  bucket        = aws_s3_bucket.web.id
  key           = "demo/${each.key}"
  source        = "${path.module}/web/${each.key}"
  etag          = filemd5("${path.module}/web/${each.key}")
  content_type  = local.content_types[regex("[^.]+$", each.key)]
  cache_control = "no-cache"
}

# The example files of the visitors' data, if the demo has any.
resource "aws_s3_object" "example" {
  for_each = local.example_files

  bucket        = aws_s3_bucket.web.id
  key           = each.key
  source        = each.value
  source_hash   = filemd5(each.value)
  content_type  = local.content_types[regex("[^.]+$", each.key)]
  cache_control = "public, max-age=86400"
}

resource "aws_cloudfront_origin_access_control" "web" {
  provider                          = aws.global
  name                              = local.web_bucket
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_cache_policy" "web" {
  provider    = aws.global
  name        = "${var.name}-web"
  comment     = "Short cache for the page."
  default_ttl = 0
  max_ttl     = 86400
  min_ttl     = 0

  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_brotli = true
    enable_accept_encoding_gzip   = true

    headers_config {
      header_behavior = "none"
    }

    cookies_config {
      cookie_behavior = "none"
    }

    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "web" {
  provider = aws.global
  name     = "${var.name}-web"

  security_headers_config {
    content_type_options {
      override = true
    }

    frame_options {
      frame_option = "DENY"
      override     = true
    }

    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = true
      override                   = true
      preload                    = true
    }

    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }

    content_security_policy {
      content_security_policy = local.csp
      override                = true
    }
  }
}

resource "aws_cloudfront_distribution" "web" {
  #checkov:skip=CKV_AWS_374:The demo is for everyone.
  #checkov:skip=CKV_AWS_68:A WAFv2 web ACL would cost more than the rest of the demo.
  #checkov:skip=CKV2_AWS_47:No WAFv2 WebACL is attached.
  #checkov:skip=CKV_AWS_310:One S3 origin is enough.
  #checkov:skip=CKV_AWS_86:The access logs are standard logging v2 (access-logs.tf); the legacy logging block needs a bucket ACL.
  #checkov:skip=CKV_AWS_174:The default CloudFront certificate allows no minimum TLS version.
  provider            = aws.global
  enabled             = true
  is_ipv6_enabled     = true
  comment             = var.name
  price_class         = "PriceClass_100"
  default_root_object = "index.html"
  http_version        = "http2and3"
  wait_for_deployment = true

  origin {
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_id                = "web"
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
    connection_attempts      = 3
    connection_timeout       = 10
  }

  default_cache_behavior {
    target_origin_id       = "web"
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD"]
    viewer_protocol_policy = "redirect-to-https"
    compress               = true

    cache_policy_id            = aws_cloudfront_cache_policy.web.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.web.id

    dynamic "function_association" {
      for_each = local.viewer_request
      content {
        event_type   = "viewer-request"
        function_arn = function_association.value
      }
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
