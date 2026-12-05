###############################################################################
# Amazon Athena
#
# Workgroup, saved queries and the .sql objects the rollup Lambda reads at runtime
# (#756). The query text lives here rather than in the S3 module because it is the
# source of truth for the named queries beside it -- the S3 object is the delivery
# mechanism, not the thing being versioned.
###############################################################################

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  # .name, not .region: the estate pins AWS provider ~> 5.0 and .region is a
  # provider-6 attribute.
  region  = data.aws_region.current.name
  name    = var.name_prefix
  db_name = replace(var.name_prefix, "-", "_")

  raw_table    = "cloudtrail_s3_data_events"
  rollup_table = "daily_object_writes"

  results_location = "s3://${var.data_bucket_name}/athena-results/"
  rollup_location  = "s3://${var.data_bucket_name}/rollup/${local.rollup_table}/"
  report_location  = "s3://${var.data_bucket_name}/reports/"
}

locals {
  query_vars = {
    db           = local.db_name
    raw          = local.raw_table
    rollup       = local.rollup_table
    window_days  = var.report_window_days
    top_n        = var.report_top_n
    prefix_depth = var.key_prefix_depth
    min_writes   = var.rollup_min_writes
  }

  # Saved queries, in the order the report renders them.
  report_queries = [
    "daily_volume",
    "top_prefixes_by_writes",
    "top_keys_by_writes",
    "writes_by_principal",
    "principal_prefix_matrix",
    "overwrite_churn",
    "failed_writes",
    "new_writers",
  ]

  all_queries = concat(local.report_queries, ["forensic_drilldown", "rollup_insert"])

  rendered_queries = {
    for q in local.all_queries :
    q => templatefile("${path.module}/sql/${q}.sql", local.query_vars)
  }
}

resource "aws_athena_workgroup" "this" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name          = local.name
  description   = "S3 object-write attribution from CloudTrail data events."
  state         = "ENABLED"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true

    # Hard stop so one unbounded scan of the raw table cannot run up a bill.
    bytes_scanned_cutoff_per_query = var.bytes_scanned_cutoff_per_query

    result_configuration {
      output_location = local.results_location

      encryption_configuration {
        encryption_option = var.kms_key_arn == null ? "SSE_S3" : "SSE_KMS"
        kms_key_arn       = var.kms_key_arn
      }
    }
  }
}

# Saved queries, so the console is usable without anyone having to find this repo.
resource "aws_athena_named_query" "this" {
  for_each = var.enable_s3_write_metrics ? toset(concat(local.report_queries, ["forensic_drilldown"])) : toset([])

  name      = "${local.name}-${each.key}"
  workgroup = aws_athena_workgroup.this[0].id
  database  = var.glue_database_name
  query     = local.rendered_queries[each.key]
}

# The same SQL, rendered into S3. The Lambda reads it from here at runtime, which
# means you can tune a query in place and see it in the next report without a
# Terraform apply. Re-applying restores the version in source control.
resource "aws_s3_object" "sql" {
  for_each = var.enable_s3_write_metrics ? local.rendered_queries : {}

  bucket       = var.data_bucket_name
  key          = "sql/${each.key}.sql"
  content      = each.value
  content_type = "application/sql"
}


###############################################################################
# One function, two schedules: rollup at 03:20 UTC, report at 04:00 UTC.
###############################################################################
