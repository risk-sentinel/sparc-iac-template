
###############################################################################
# s3-write-metrics derived data bucket (#756)
#
# Holds the three derived artefacts: the Parquet rollup (the "lightweight db"),
# Athena query results, and the rendered HTML report. A second bucket in this
# module rather than a module of its own — it is an S3 bucket, and modules/logging
# already precedents a module owning more than one.
#
# Enable-gated so an adopter that does not want the analytics surface builds
# nothing here.
###############################################################################

resource "aws_s3_bucket" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket        = var.write_metrics_bucket_name
  force_destroy = false
  tags          = { Name = var.write_metrics_bucket_name }
}

# S3 access logging, matching every other bucket in this estate (uploads and
# artifacts both log to the audit bucket under s3-access-logs/). Upstream ships
# no logging because it does not know where a consumer would send it; here the
# destination exists, so the bucket is logged rather than excused.
resource "aws_s3_bucket_logging" "write_metrics" {
  # Both conditions, not just the enable: logging is skipped when no destination
  # was supplied, which is how a fork with no audit bucket opts out.
  count = var.enable_s3_write_metrics && var.write_metrics_access_log_bucket_name != "" ? 1 : 0

  bucket        = aws_s3_bucket.write_metrics[0].id
  target_bucket = var.write_metrics_access_log_bucket_name
  target_prefix = "s3-access-logs/${var.write_metrics_bucket_name}/"
}

resource "aws_s3_bucket_public_access_block" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket                  = aws_s3_bucket.write_metrics[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket = aws_s3_bucket.write_metrics[0].id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket = aws_s3_bucket.write_metrics[0].id

  rule {
    apply_server_side_encryption_by_default {
      # aws:kms unconditionally, matching the uploads bucket. The module
      # already takes kms_key_arn; a null there means the AWS-managed key.
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket = aws_s3_bucket.write_metrics[0].id

  rule {
    id     = "athena-results"
    status = "Enabled"

    filter {
      prefix = "athena-results/"
    }

    dynamic "expiration" {
      for_each = var.write_metrics_retention_days > 0 ? [1] : []
      content {
        days = var.write_metrics_retention_days
      }
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  rule {
    id     = "reports"
    status = "Enabled"

    filter {
      prefix = "reports/history/"
    }

    dynamic "expiration" {
      for_each = var.write_metrics_retention_days > 0 ? [1] : []
      content {
        days = var.write_metrics_retention_days
      }
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  dynamic "rule" {
    for_each = var.write_metrics_retention_days > 0 ? [1] : []
    content {
      id     = "rollup"
      status = "Enabled"

      filter {
        prefix = "rollup/"
      }

      expiration {
        days = var.write_metrics_retention_days
      }

      abort_incomplete_multipart_upload {
        days_after_initiation = 7
      }
    }
  }

  rule {
    id     = "abort-mpu"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "write_metrics" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.write_metrics[0].arn, "${aws_s3_bucket.write_metrics[0].arn}/*"]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "write_metrics" {
  count = var.enable_s3_write_metrics ? 1 : 0

  bucket = aws_s3_bucket.write_metrics[0].id
  policy = data.aws_iam_policy_document.write_metrics.json
}
