# The demo was the module of the repository; its site stays, at the same
# address, and the rest of the module (API, functions, table, user pool) goes.
moved {
  from = module.contacts.aws_s3_bucket.web
  to   = aws_s3_bucket.web
}

moved {
  from = module.contacts.aws_s3_bucket_public_access_block.web
  to   = aws_s3_bucket_public_access_block.web
}

moved {
  from = module.contacts.aws_s3_bucket_ownership_controls.web
  to   = aws_s3_bucket_ownership_controls.web
}

moved {
  from = module.contacts.aws_s3_bucket_server_side_encryption_configuration.web
  to   = aws_s3_bucket_server_side_encryption_configuration.web
}

moved {
  from = module.contacts.aws_s3_bucket_lifecycle_configuration.web
  to   = aws_s3_bucket_lifecycle_configuration.web
}

moved {
  from = module.contacts.aws_s3_bucket_policy.web
  to   = aws_s3_bucket_policy.web
}

moved {
  from = module.contacts.aws_s3_object.config
  to   = aws_s3_object.config
}

moved {
  from = module.contacts.aws_cloudfront_origin_access_control.web
  to   = aws_cloudfront_origin_access_control.web
}

moved {
  from = module.contacts.aws_cloudfront_cache_policy.web
  to   = aws_cloudfront_cache_policy.web
}

moved {
  from = module.contacts.aws_cloudfront_response_headers_policy.web
  to   = aws_cloudfront_response_headers_policy.web
}

moved {
  from = module.contacts.aws_cloudfront_distribution.web
  to   = aws_cloudfront_distribution.web
}

moved {
  from = module.contacts.aws_cloudwatch_log_delivery_source.access
  to   = aws_cloudwatch_log_delivery_source.access
}

moved {
  from = module.contacts.aws_cloudwatch_log_delivery_destination.access
  to   = aws_cloudwatch_log_delivery_destination.access
}

moved {
  from = module.contacts.aws_cloudwatch_log_delivery.access
  to   = aws_cloudwatch_log_delivery.access
}

moved {
  from = module.contacts.aws_s3_object.web["index.html"]
  to   = aws_s3_object.index
}

moved {
  from = module.contacts.aws_s3_object.web
  to   = aws_s3_object.web
}

moved {
  from = module.contacts.aws_s3_object.legal
  to   = aws_s3_object.legal
}
