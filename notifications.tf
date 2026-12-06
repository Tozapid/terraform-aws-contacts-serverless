# Notifications by mail (lambda/notifications.py): a function that EventBridge
# wakes every hour. A user who chose reminders in Settings → Notifications
# gets, at the hour they chose in their own time zone, one mail with the
# birthdays, anniversaries and other dates of their cards coming up; an
# administrator who asked for it hears about a new release. Only with
# local.alerts, as the mails about a failing sync: the demo sends nothing.

resource "aws_cloudwatch_log_group" "notifications" {
  #checkov:skip=CKV_AWS_158:CloudWatch's own encryption is enough for these logs. A customer managed key would add a monthly charge.
  #checkov:skip=CKV_AWS_338:Thirty days is enough for this private app and keeps the log bill small.
  count = local.alerts ? 1 : 0

  name              = "/aws/lambda/${local.notifications_function}"
  retention_in_days = 30
}

resource "aws_lambda_function" "notifications" {
  #checkov:skip=CKV_AWS_50:X-Ray is disabled to avoid extra cost on a low-traffic app.
  #checkov:skip=CKV_AWS_115:Reserved concurrency is left to the account pool.
  #checkov:skip=CKV_AWS_116:A failed run is logged; the next hour comes on schedule, and a user not reminded today is reminded tomorrow.
  #checkov:skip=CKV_AWS_117:The function calls public AWS endpoints and the release feed on GitHub.
  #checkov:skip=CKV_AWS_173:Environment values are names and addresses, not secrets.
  #checkov:skip=CKV_AWS_272:Code signing is not used for this internal function.
  count = local.alerts ? 1 : 0

  function_name = local.notifications_function
  role          = aws_iam_role.lambda.arn
  runtime       = local.python_runtime
  architectures = ["arm64"]
  handler       = "notifications.handler"
  memory_size   = 256
  # Every card of every user whose hour it is.
  timeout = 300

  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256

  environment {
    variables = {
      PYTHON_LAZY_IMPORTS = local.python_lazy_imports
      TABLE_NAME          = aws_dynamodb_table.main.name
      USER_POOL_ID        = aws_cognito_user_pool.main.id
      ADMIN_GROUP         = aws_cognito_user_group.admins.name
      SITE_URL            = local.site_url
      UID_DOMAIN          = local.site_host
      SENDER              = var.sender_address
      VERSION             = local.version
      RELEASES_REPOSITORY = var.releases_repository
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.notifications[0].name
  }

  depends_on = [aws_iam_role_policy.lambda]

  lifecycle {
    precondition {
      condition     = local.custom_domain && endswith(var.sender_address, "@${var.domain_name}")
      error_message = "sender_address has to be on domain_name, which the stack makes an SES identity."
    }
  }
}

# A run is not retried: a retry could mail a reminder twice.
resource "aws_lambda_function_event_invoke_config" "notifications" {
  count = local.alerts ? 1 : 0

  function_name          = aws_lambda_function.notifications[0].function_name
  maximum_retry_attempts = 0
}

resource "aws_cloudwatch_event_rule" "notifications" {
  count = local.alerts ? 1 : 0

  name                = "${local.name}-notifications"
  description         = "Mails the reminders that are due this hour."
  schedule_expression = "cron(0 * * * ? *)"
}

resource "aws_cloudwatch_event_target" "notifications" {
  count = local.alerts ? 1 : 0

  rule = aws_cloudwatch_event_rule.notifications[0].name
  arn  = aws_lambda_function.notifications[0].arn
}

resource "aws_lambda_permission" "notifications" {
  count = local.alerts ? 1 : 0

  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.notifications[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.notifications[0].arn
}
