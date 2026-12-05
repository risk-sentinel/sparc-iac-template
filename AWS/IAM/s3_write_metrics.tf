# =============================================================================
# s3-write-metrics rollup/report Lambda role (#756)
#
# Centralized here per the IAM-locality rule (#238). The Lambda function, log
# group, Glue catalog, Athena workgroup and derived data bucket all live in
# AWS/ECS/modules/s3_write_metrics/; this declares only the identity, and that
# module consumes the ARN.
#
# Every resource ARN below is CONSTRUCTED from the name prefix rather than
# referencing the resource attribute, because those resources live in the
# consuming module — referencing them here is the module-level dependency cycle
# #238 exists to prevent. The names are deterministic:
#
#   log group        /aws/lambda/<prefix>
#   athena workgroup <prefix>
#   glue database    <prefix with dashes -> underscores>
#   data bucket      <prefix>-data-<account>-<region>
#
# Upstream (sparc-validate/s3-write-metrics) declares this role inside the
# module; the relocation is the one structural change made when porting.
# =============================================================================

locals {
  swm_name     = "${local.name_prefix}-${var.s3_write_metrics_name_suffix}"
  swm_db_name  = replace(local.swm_name, "-", "_")
  swm_data_arn = "arn:aws:s3:::${local.swm_name}-data-${local.account_id}-${data.aws_region.current.name}"
  swm_log_arn  = "arn:aws:s3:::${var.s3_write_metrics_log_bucket_name}"
}

data "aws_iam_policy_document" "s3_write_metrics_assume" {
  count = var.enable_s3_write_metrics ? 1 : 0

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "s3_write_metrics" {
  count              = var.enable_s3_write_metrics ? 1 : 0
  name               = "${local.swm_name}-lambda"
  assume_role_policy = data.aws_iam_policy_document.s3_write_metrics_assume[0].json
  tags               = { Name = "${local.swm_name}-lambda" }
}

data "aws_iam_policy_document" "s3_write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  statement {
    sid       = "Logs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${data.aws_region.current.name}:${local.account_id}:log-group:/aws/lambda/${local.swm_name}:*"]
  }

  # Required by tracing_config mode = "Active" on the function.
  statement {
    sid       = "XRay"
    effect    = "Allow"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"]
  }

  statement {
    sid    = "Athena"
    effect = "Allow"
    actions = [
      "athena:StartQueryExecution",
      "athena:StopQueryExecution",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetQueryResultsStream",
      "athena:GetWorkGroup",
    ]
    resources = ["arn:aws:athena:${data.aws_region.current.name}:${local.account_id}:workgroup/${local.swm_name}"]
  }

  statement {
    sid       = "AthenaCatalog"
    effect    = "Allow"
    actions   = ["athena:GetDataCatalog", "athena:GetDatabase", "athena:GetTableMetadata", "athena:ListTableMetadata"]
    resources = ["arn:aws:athena:${data.aws_region.current.name}:${local.account_id}:datacatalog/AwsDataCatalog"]
  }

  # Partition writes are the nightly rollup's job. ci-execute deliberately does
  # NOT hold these — it creates the schema, this role populates it.
  statement {
    sid    = "Glue"
    effect = "Allow"
    actions = [
      "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables",
      "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition",
      "glue:CreatePartition", "glue:BatchCreatePartition", "glue:UpdatePartition",
      "glue:DeletePartition", "glue:BatchDeletePartition", "glue:UpdateTable",
    ]
    resources = [
      "arn:aws:glue:${data.aws_region.current.name}:${local.account_id}:catalog",
      "arn:aws:glue:${data.aws_region.current.name}:${local.account_id}:database/${local.swm_db_name}",
      "arn:aws:glue:${data.aws_region.current.name}:${local.account_id}:table/${local.swm_db_name}/*",
    ]
  }

  statement {
    sid       = "ReadRawCloudTrail"
    effect    = "Allow"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${local.swm_log_arn}/*"]
  }

  statement {
    sid       = "ListRawCloudTrail"
    effect    = "Allow"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [local.swm_log_arn]
  }

  statement {
    sid    = "WriteDerived"
    effect = "Allow"
    actions = [
      "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
      "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts",
    ]
    resources = ["${local.swm_data_arn}/*"]
  }

  statement {
    sid       = "ListDerived"
    effect    = "Allow"
    actions   = ["s3:ListBucket", "s3:ListBucketMultipartUploads", "s3:GetBucketLocation"]
    resources = [local.swm_data_arn]
  }

  # The trail's objects are encrypted with the TRAIL's CMK, not ours. Without
  # this, s3:GetObject succeeds and the decrypt fails — which surfaces as a
  # confusing AccessDenied from Athena rather than from KMS.
  dynamic "statement" {
    for_each = length(var.s3_write_metrics_source_log_kms_key_arns) > 0 ? [1] : []
    content {
      sid       = "KmsReadSourceLogs"
      effect    = "Allow"
      actions   = ["kms:Decrypt", "kms:DescribeKey"]
      resources = var.s3_write_metrics_source_log_kms_key_arns
    }
  }
}

resource "aws_iam_role_policy" "s3_write_metrics" {
  count  = var.enable_s3_write_metrics ? 1 : 0
  name   = "${local.swm_name}-lambda"
  role   = aws_iam_role.s3_write_metrics[0].id
  policy = data.aws_iam_policy_document.s3_write_metrics[0].json
}
