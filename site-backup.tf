# Backups of the whole site (var.site_backup): the table, the users, the files and
# the SSM parameters under /<name>/ go to a bucket of their own, each backup
# one full archive <name>-<version>-<date>.tar.gz, on a schedule that the
# administrators set on the page (Settings → Backups).
# The function is lambda/site_backup.py, the same in every *-serverless
# module; what it backs up is in its environment. scripts/restore_backup.py
# puts a backup back.

locals {
  site_backup = var.site_backup
  # The buckets of the users' files, by the name the backup lists them under.
  site_backup_files = {
    photos = aws_s3_bucket.photos.id
  }
  site_backup_bucket        = "${local.name}-backups-${local.account_id}"
  site_backup_function      = "${local.name}-site-backup"
  site_backup_function_arn  = "arn:aws:lambda:${local.region}:${local.account_id}:function:${local.site_backup_function}"
  site_backup_schedule_name = "${local.name}-site-backup"
}

resource "aws_s3_bucket" "site_backup" {
  #checkov:skip=CKV_AWS_144:The backups are themselves the copy; a second region would double the bill.
  #checkov:skip=CKV_AWS_145:The AWS managed key aws/s3 encrypts the backups; a customer managed key would add a monthly charge.
  #checkov:skip=CKV2_AWS_62:Only the backup function writes here. Event notifications are not needed.
  #checkov:skip=CKV_AWS_18:Only the backup function reads and writes here; CloudTrail has its calls.
  #checkov:skip=CKV_AWS_21:Every backup is a new archive; the function deletes them by the retention the administrators set.
  #checkov:skip=CKV2_AWS_61:The retention is a setting of the page, applied by the function after each backup.
  count = local.site_backup ? 1 : 0

  bucket = local.site_backup_bucket
}

resource "aws_s3_bucket_public_access_block" "site_backup" {
  count = local.site_backup ? 1 : 0

  bucket                  = aws_s3_bucket.site_backup[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site_backup" {
  count = local.site_backup ? 1 : 0

  bucket = aws_s3_bucket.site_backup[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# SSE-KMS with the AWS managed key: the backups hold the secret parameters.
resource "aws_s3_bucket_server_side_encryption_configuration" "site_backup" {
  count = local.site_backup ? 1 : 0

  bucket = aws_s3_bucket.site_backup[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "site_backup" {
  count = local.site_backup ? 1 : 0

  bucket = aws_s3_bucket.site_backup[0].id

  rule {
    id     = "abort-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

resource "aws_s3_bucket_policy" "site_backup" {
  count = local.site_backup ? 1 : 0

  bucket = aws_s3_bucket.site_backup[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.site_backup[0].arn, "${aws_s3_bucket.site_backup[0].arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.site_backup]
}

resource "aws_cloudwatch_log_group" "site_backup" {
  #checkov:skip=CKV_AWS_158:CloudWatch's own encryption is enough for these logs. A customer managed key would add a monthly charge.
  #checkov:skip=CKV_AWS_338:Thirty days is enough to look into a failed backup and keeps the log bill small.
  count = local.site_backup ? 1 : 0

  name              = "/aws/lambda/${local.site_backup_function}"
  retention_in_days = 30
}

data "archive_file" "site_backup" {
  count = local.site_backup ? 1 : 0

  type = "zip"
  source {
    content  = file("${path.module}/lambda/site_backup.py")
    filename = "site_backup.py"
  }
  output_path      = "${path.root}/.build/${local.site_backup_function}.zip"
  output_file_mode = "0644"
}

data "aws_iam_policy_document" "site_backup" {
  count = local.site_backup ? 1 : 0

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.site_backup[0].arn}:*"]
  }

  statement {
    sid       = "ReadTheTable"
    actions   = ["dynamodb:Scan", "dynamodb:DescribeTable"]
    resources = [aws_dynamodb_table.main.arn]
  }

  statement {
    sid = "ReadTheUsers"
    actions = [
      "cognito-idp:ListUsers",
      "cognito-idp:ListGroups",
      "cognito-idp:AdminGetUser",
      "cognito-idp:AdminListGroupsForUser",
    ]
    resources = [aws_cognito_user_pool.main.arn]
  }

  statement {
    sid       = "ReadTheParameters"
    actions   = ["ssm:GetParametersByPath"]
    resources = ["arn:aws:ssm:${local.region}:${local.account_id}:parameter/${local.name}", "arn:aws:ssm:${local.region}:${local.account_id}:parameter/${local.name}/*"]
  }

  dynamic "statement" {
    for_each = length(local.site_backup_files) > 0 ? [1] : []

    content {
      sid       = "ListTheFiles"
      actions   = ["s3:ListBucket"]
      resources = [for name in values(local.site_backup_files) : "arn:aws:s3:::${name}"]
    }
  }

  dynamic "statement" {
    for_each = length(local.site_backup_files) > 0 ? [1] : []

    content {
      sid       = "ReadTheFiles"
      actions   = ["s3:GetObject"]
      resources = [for name in values(local.site_backup_files) : "arn:aws:s3:::${name}/*"]
    }
  }

  statement {
    sid       = "ListTheBackups"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.site_backup[0].arn]
  }

  # The archive goes up in parts; a failed backup drops its unfinished upload.
  statement {
    sid       = "WriteTheBackups"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = ["${aws_s3_bucket.site_backup[0].arn}/*"]
  }

  # The settings of the page rewrite the time of the schedule.
  statement {
    sid       = "Reschedule"
    actions   = ["scheduler:GetSchedule", "scheduler:UpdateSchedule"]
    resources = ["arn:aws:scheduler:${local.region}:${local.account_id}:schedule/default/${local.site_backup_schedule_name}"]
  }

  statement {
    sid       = "PassTheSchedulerRole"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.site_backup_scheduler[0].arn]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["scheduler.amazonaws.com"]
    }
  }

  # A backup started on the page, and a long one that goes on.
  statement {
    sid       = "StartItself"
    actions   = ["lambda:InvokeFunction"]
    resources = [local.site_backup_function_arn]
  }
}

resource "aws_iam_role" "site_backup" {
  count = local.site_backup ? 1 : 0

  name               = local.site_backup_function
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "site_backup" {
  count = local.site_backup ? 1 : 0

  name   = local.site_backup_function
  role   = aws_iam_role.site_backup[0].id
  policy = data.aws_iam_policy_document.site_backup[0].json
}

resource "aws_lambda_function" "site_backup" {
  #checkov:skip=CKV_AWS_50:X-Ray is disabled to avoid extra cost on a function that runs once a day.
  #checkov:skip=CKV_AWS_115:Reserved concurrency is left to the account pool.
  #checkov:skip=CKV_AWS_116:A failed backup is marked failed in its manifest and the next one runs on schedule.
  #checkov:skip=CKV_AWS_117:The function calls public AWS endpoints only.
  #checkov:skip=CKV_AWS_173:Environment values are names, not secrets.
  #checkov:skip=CKV_AWS_272:Code signing is not used for this internal function.
  count = local.site_backup ? 1 : 0

  function_name = local.site_backup_function
  role          = aws_iam_role.site_backup[0].arn
  runtime       = local.python_runtime
  architectures = ["arm64"]
  handler       = "site_backup.handler"
  memory_size   = 512
  # A big backup goes on in a new invocation before this runs out.
  timeout = 900
  # /tmp holds the table and the next part of the archive.
  ephemeral_storage {
    size = 2048
  }

  filename         = data.archive_file.site_backup[0].output_path
  source_code_hash = data.archive_file.site_backup[0].output_base64sha256

  environment {
    variables = {
      PYTHON_LAZY_IMPORTS = local.python_lazy_imports
      BACKUP_BUCKET       = aws_s3_bucket.site_backup[0].id
      SITE_NAME           = local.name
      TABLE_NAME          = aws_dynamodb_table.main.name
      USER_POOL_ID        = aws_cognito_user_pool.main.id
      FILE_BUCKETS        = jsonencode(local.site_backup_files)
      SSM_PATH            = "/${local.name}/"
      ADMIN_GROUP         = aws_cognito_user_group.admins.name
      SCHEDULE_NAME       = local.site_backup_schedule_name
      SCHEDULE_GROUP      = "default"
      APP_VERSION         = local.version
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.site_backup[0].name
  }

  depends_on = [aws_iam_role_policy.site_backup]
}

# Not retried: a backup that failed is marked so, and a second run of the
# same event would start a second backup.
resource "aws_lambda_function_event_invoke_config" "site_backup" {
  count = local.site_backup ? 1 : 0

  function_name          = aws_lambda_function.site_backup[0].function_name
  maximum_retry_attempts = 0
}

data "aws_iam_policy_document" "site_backup_scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "site_backup_scheduler" {
  count = local.site_backup ? 1 : 0

  name               = "${local.site_backup_function}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.site_backup_scheduler_assume.json
}

resource "aws_iam_role_policy" "site_backup_scheduler" {
  count = local.site_backup ? 1 : 0

  name = "${local.site_backup_function}-scheduler"
  role = aws_iam_role.site_backup_scheduler[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = local.site_backup_function_arn
    }]
  })
}

# Every day at 03:00 UTC until the administrators change it on the page; the
# function rewrites the expression, the time zone and the state, which
# Terraform then leaves alone.
resource "aws_scheduler_schedule" "site_backup" {
  #checkov:skip=CKV_AWS_297:The schedule holds no data, only the action to run; the AWS owned key is enough.
  count = local.site_backup ? 1 : 0

  name        = local.site_backup_schedule_name
  group_name  = "default"
  description = "Backs up ${local.name} (Settings → Backups on the page)."

  schedule_expression          = "cron(0 3 * * ? *)"
  schedule_expression_timezone = "UTC"
  state                        = "ENABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.site_backup[0].arn
    role_arn = aws_iam_role.site_backup_scheduler[0].arn
    input    = jsonencode({ action = "scheduled" })

    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
  }

  lifecycle {
    ignore_changes = [schedule_expression, schedule_expression_timezone, state]
  }
}

# The page talks to the function under /api/backups; it lets administrators
# in only (the Cognito group in ADMIN_GROUP).
resource "aws_apigatewayv2_integration" "site_backup" {
  count = local.site_backup ? 1 : 0

  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.site_backup[0].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "site_backup" {
  for_each = local.site_backup ? toset(["ANY /api/backups", "ANY /api/backups/{proxy+}"]) : toset([])

  api_id             = aws_apigatewayv2_api.http.id
  route_key          = each.key
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
  target             = "integrations/${aws_apigatewayv2_integration.site_backup[0].id}"
}

resource "aws_lambda_permission" "site_backup_api" {
  count = local.site_backup ? 1 : 0

  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.site_backup[0].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
}
