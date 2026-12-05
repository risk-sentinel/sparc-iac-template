output "write_metrics_workgroup_name" {
  description = "Athena workgroup for the s3-write-metrics surface. Null when disabled."
  value       = try(aws_athena_workgroup.this[0].name, null)
}

output "report_queries" {
  description = "Saved query names the report renders, in page order. The Lambda needs this list to know what to run; without it the report is an empty page (#776)."
  value       = var.enable_s3_write_metrics ? local.report_queries : []
}
