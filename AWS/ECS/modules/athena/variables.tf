variable "enable_s3_write_metrics" {
  description = "Build the s3-write-metrics analytics surface. Matches the enable-per-function pattern the lambda module already uses, so an adopter that does not want it builds nothing here."
  type        = bool
  default     = false
}

variable "name_prefix" {
  description = "Name prefix, e.g. example-write-metrics. Glue and Athena identifiers cannot contain dashes, so the database name is derived by replacing them with underscores."
  type        = string
  default     = ""
}

variable "data_bucket_name" {
  description = "Bucket holding Athena results, the Parquet rollup and rendered reports. Owned by the s3 module."
  type        = string
  default     = ""
}

variable "glue_database_name" {
  description = "Glue database the queries run against. Owned by the glue module."
  type        = string
  default     = ""
}

variable "kms_key_arn" {
  description = "CMK for Athena result encryption. Null uses SSE-S3."
  type        = string
  default     = null
}

variable "bytes_scanned_cutoff_per_query" {
  description = "Workgroup scan cutoff. Catches a query that forgot to filter on the projected partition key before it becomes a bill."
  type        = number
  default     = 10737418240
}

variable "key_prefix_depth" {
  description = "Path segments of the object key grouped into key_prefix."
  type        = number
  default     = 2
}

variable "rollup_min_writes" {
  description = "Minimum writes for a row to survive the rollup. Above 1 permanently drops rows and every downstream total undercounts."
  type        = number
  default     = 1
}

variable "report_window_days" {
  description = "Days of rollup the report covers."
  type        = number
  default     = 14
}

variable "report_top_n" {
  description = "Rows per report table."
  type        = number
  default     = 25
}
