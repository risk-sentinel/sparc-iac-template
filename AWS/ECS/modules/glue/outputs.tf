output "write_metrics_database_name" {
  description = "Glue database for the s3-write-metrics surface. Null when disabled."
  value       = try(aws_glue_catalog_database.this[0].name, null)
}

output "write_metrics_raw_table" {
  description = "Partition-projected table over the trail's CloudTrail logs."
  value       = local.raw_table
}

output "write_metrics_rollup_table" {
  description = "Parquet rollup table the nightly job writes."
  value       = local.rollup_table
}
