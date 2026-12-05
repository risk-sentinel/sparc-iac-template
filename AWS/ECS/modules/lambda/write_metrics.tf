data "aws_partition" "current" {}


###############################################################################
# s3-write-metrics rollup/report function (#756)
#
# Fifth function in this module, enable-gated like the other four. One function,
# two schedules: the nightly Athena rollup and the report render.
#
# Its execution role is declared in AWS/IAM (#238) and passed in; the Glue
# database, Athena workgroup and data bucket it reads are owned by their own
# service modules and arrive as inputs.
###############################################################################

data "archive_file" "write_metrics" {
  type        = "zip"
  source_file = "${path.module}/scripts/write_metrics_handler.py"
  output_path = "${path.module}/.build/${var.write_metrics_name_prefix}-lambda.zip"
}

# IAM lives in AWS/ECS/modules/iam/ (#238): every role, policy and attachment in
# this estate is declared there, and service modules consume identities as input
# variables rather than creating their own. The Lambda's role and inline policy
# were defined here upstream; they are now s3_write_metrics.tf in that module,
# and this module takes the ARN.
#
# That relocation is also why the policy constructs its resource ARNs from the
# name prefix instead of referencing var.write_metrics_glue_database and
# friends: those resources live HERE, so referencing them from modules/iam would
# be a module-level dependency cycle. #238 prescribes constructing the ARN.
resource "aws_cloudwatch_log_group" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name              = "/aws/lambda/${var.write_metrics_name_prefix}"
  retention_in_days = var.write_metrics_log_retention_days
  kms_key_id        = var.write_metrics_logs_kms_key_arn
}

resource "aws_lambda_function" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  function_name = var.write_metrics_name_prefix
  role          = var.write_metrics_role_arn
  handler       = "write_metrics_handler.handler"
  runtime       = "python3.12"
  architectures = ["arm64"]

  # X-Ray active tracing (CKV_AWS_50), matching every other Lambda in this
  # estate. Remediated rather than accepted because it is one block and this
  # function fans out to Athena, Glue and two S3 buckets — the trace is what
  # tells you which of them was slow or denied when a nightly rollup misses.
  tracing_config {
    mode = "Active"
  }
  timeout          = var.write_metrics_timeout_seconds
  memory_size      = 512
  filename         = data.archive_file.write_metrics.output_path
  source_code_hash = data.archive_file.write_metrics.output_base64sha256

  environment {
    variables = {
      ATHENA_DATABASE    = var.write_metrics_glue_database
      ATHENA_WORKGROUP   = var.write_metrics_athena_workgroup
      SQL_BUCKET         = var.write_metrics_bucket_name
      SQL_PREFIX         = "sql/"
      ROLLUP_BUCKET      = var.write_metrics_bucket_name
      ROLLUP_PREFIX      = "rollup/${var.write_metrics_rollup_table}/"
      ROLLUP_TABLE       = var.write_metrics_rollup_table
      REPORT_BUCKET      = var.write_metrics_bucket_name
      REPORT_PREFIX      = "reports/"
      LOOKBACK_DAYS      = tostring(var.write_metrics_lookback_days)
      REPORT_QUERIES     = join(",", var.write_metrics_report_queries)
      REPORT_WINDOW_DAYS = tostring(var.write_metrics_report_window_days)
      DEFAULT_MODE       = "rollup"
      # Every S3 call passes ExpectedBucketOwner. A bucket name is a global
      # namespace: if one of ours were ever deleted, another account could take
      # the name and our own Lambda would read or write to it without noticing.
      BUCKET_OWNER = data.aws_caller_identity.current.account_id
    }
  }

  # aws_iam_role_policy.lambda dropped from this list with the IAM relocation
  # (#238). The inline policy now lives in modules/iam and is applied before this
  # module is evaluated, because the root passes its ARN in — terraform cannot
  # build the module's inputs until the role exists.
  depends_on = [
    aws_cloudwatch_log_group.write_metrics,
  ]
}

###############################################################################
# Schedules
###############################################################################

resource "aws_cloudwatch_event_rule" "write_metrics_rollup" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name                = "${var.write_metrics_name_prefix}-rollup"
  description         = "Compact CloudTrail S3 data events into the daily rollup."
  schedule_expression = var.write_metrics_rollup_schedule
}

resource "aws_cloudwatch_event_target" "write_metrics_rollup" {
  count = var.enable_s3_write_metrics ? 1 : 0

  rule      = aws_cloudwatch_event_rule.write_metrics_rollup[0].name
  target_id = "lambda"
  arn       = aws_lambda_function.write_metrics[0].arn
  input     = jsonencode({ mode = "rollup" })
}

resource "aws_lambda_permission" "write_metrics_rollup" {
  count = var.enable_s3_write_metrics ? 1 : 0

  statement_id  = "AllowEventBridgeRollup"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.write_metrics[0].function_name
  principal     = "events.${data.aws_partition.current.dns_suffix}"
  source_arn    = aws_cloudwatch_event_rule.write_metrics_rollup[0].arn
}

resource "aws_cloudwatch_event_rule" "write_metrics_report" {
  count = var.enable_s3_write_metrics && var.write_metrics_enable_report ? 1 : 0

  name                = "${var.write_metrics_name_prefix}-report"
  description         = "Render the static S3 write-attribution report."
  schedule_expression = var.write_metrics_report_schedule
}

resource "aws_cloudwatch_event_target" "write_metrics_report" {
  count = var.enable_s3_write_metrics && var.write_metrics_enable_report ? 1 : 0

  rule      = aws_cloudwatch_event_rule.write_metrics_report[0].name
  target_id = "lambda"
  arn       = aws_lambda_function.write_metrics[0].arn
  input     = jsonencode({ mode = "report" })
}

resource "aws_lambda_permission" "write_metrics_report" {
  count = var.enable_s3_write_metrics && var.write_metrics_enable_report ? 1 : 0

  statement_id  = "AllowEventBridgeReport"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.write_metrics[0].function_name
  principal     = "events.${data.aws_partition.current.dns_suffix}"
  source_arn    = aws_cloudwatch_event_rule.write_metrics_report[0].arn
}

###############################################################################
# Alarm on rollup failure - a silent metrics pipeline is worse than none.
###############################################################################
