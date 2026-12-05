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

variable "existing_log_bucket_name" {
  description = "Bucket holding the existing trail's CloudTrail logs."
  type        = string
  default     = ""
}

variable "existing_log_key_prefix" {
  description = "Key prefix ahead of AWSLogs/ in that bucket. A path built without it lists EMPTY rather than erroring, so the table would silently match nothing."
  type        = string
  default     = ""
}

variable "rollup_bucket_name" {
  description = "Bucket the Parquet rollup is written to. Owned by the s3 module."
  type        = string
  default     = ""
}

variable "source_account_ids" {
  description = "Accounts whose CloudTrail paths are projected. Empty defaults to this account."
  type        = list(string)
  default     = []
}

variable "source_regions" {
  description = "Regions whose paths are projected. S3 object-level events are logged in the BUCKET's region, and accounts x regions is a cross product of projected partitions -- list only what can actually match."
  type        = list(string)
  default     = []
}

variable "projection_start_date" {
  description = "First projected partition date, yyyy/MM/dd. Set it to the day this goes live; earlier only costs empty-partition probes."
  type        = string
  default     = ""
}

variable "key_prefix_depth" {
  description = "Path segments of the object key grouped into key_prefix."
  type        = number
  default     = 2
}
