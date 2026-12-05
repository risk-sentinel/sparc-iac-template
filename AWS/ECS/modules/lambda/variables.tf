variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

# ---------------------------------------------------------------------------
# Secret Alert Lambda
# ---------------------------------------------------------------------------

variable "enable_secret_alert" {
  description = "Enable the secret-alert Lambda for identity-enriched app-secrets notifications"
  type        = bool
  default     = true
}

variable "sns_topic_arn" {
  description = "SNS topic ARN for alert notifications"
  type        = string
}

variable "cloudtrail_log_group_arn" {
  description = "ARN of the CloudTrail CloudWatch log group (for Lambda permission)"
  type        = string
  default     = ""
}

variable "kms_key_arn" {
  description = "KMS CMK ARN for Lambda env var encryption and log group encryption (null uses AWS-managed key)"
  type        = string
  default     = null
}

variable "ci_role_name" {
  description = "IAM role name to exclude from secret alerts (CI/CD automation)"
  type        = string
  default     = "sparc-iac-github-actions"
}

# ---------------------------------------------------------------------------
# Admin Credential Rotation Lambda (#151)
# ---------------------------------------------------------------------------

variable "enable_admin_rotation" {
  description = "Enable the admin-credential rotation Lambda (#151). Requires SPARC's POST /api/admin/refresh_credentials endpoint to be live (SPARC #403)."
  type        = bool
  default     = false
}

variable "admin_secret_arn" {
  description = "ARN of the admin-credentials secret in Secrets Manager. The rotation Lambda is scoped to this single secret."
  type        = string
  default     = ""
}

variable "rotation_lambda_token_secret_arn" {
  description = "ARN of the SPARC service-account Bearer-token secret (#197). Lambda fetches this on each invocation and uses it as Authorization: Bearer <token> against POST /api/admin/refresh_credentials. Operator-populated post-apply per the runbook."
  type        = string
  default     = ""
}

variable "sparc_api_base_url" {
  description = "Base URL the rotation Lambda calls for POST /api/admin/refresh_credentials. Typically the Route 53 FQDN of the SPARC service when configured, falling back to the ALB DNS name."
  type        = string
  default     = ""
}

variable "vpc_subnet_ids" {
  description = "Private subnet IDs the admin-rotation Lambda attaches to so it can reach the SPARC ALB inside the VPC."
  type        = list(string)
  default     = []
}

variable "vpc_security_group_id" {
  description = "Security group ID for the admin-rotation Lambda's ENIs. Must permit egress to the ALB (443) and to the AWS-service endpoints used by the Lambda runtime."
  type        = string
  default     = ""
}

variable "admin_rotation_period_days" {
  description = "Days between automatic admin-credentials rotations. Default 30 per IA-5(1) baseline."
  type        = number
  default     = 30
}

variable "secret_alert_role_arn" {
  description = "Execution role ARN for the secret-alert Lambda. Provided by modules/iam/ (#238: IAM-locality rule). Empty string when enable_secret_alert=false."
  type        = string
  default     = ""
}

variable "admin_rotation_role_arn" {
  description = "Execution role ARN for the admin-rotation Lambda. Provided by modules/iam/. Empty string when enable_admin_rotation=false."
  type        = string
  default     = ""
}

# --- SES email forwarder (#528 Phase 2) ---
variable "enable_ses_forwarder" {
  description = "Provision the SES email-forwarder Lambda (#528)."
  type        = bool
  default     = false
}

variable "ses_forwarder_role_arn" {
  description = "Execution role ARN for the SES forwarder Lambda (declared in modules/iam, #238)."
  type        = string
  default     = ""
}

variable "ses_inbound_bucket" {
  description = "S3 bucket the SES S3-action writes raw inbound mail to (created in modules/ses_email)."
  type        = string
  default     = ""
}

variable "ses_inbound_prefix" {
  description = "Key prefix the SES S3-action uses for raw inbound mail."
  type        = string
  default     = "inbound/"
}

variable "ses_from_address" {
  description = "Verified domain address the forwarder re-sends as (Reply-To keeps the original sender)."
  type        = string
  default     = ""
}

variable "ses_destinations" {
  description = "Addresses the forwarder delivers to."
  type        = list(string)
  default     = []
}

# --- Hibernate/Wake watchdog (#573) ----------------------------------------

variable "enable_hibernate_watchdog" {
  description = "Deploy the hibernate/wake desired-state watchdog (Lambda + EventBridge Scheduler + alarms) (#573)"
  type        = bool
  default     = false
}

variable "hibernate_watchdog_role_arn" {
  description = "Execution role ARN for the hibernate watchdog Lambda (created in modules/iam per #238)"
  type        = string
  default     = ""
}

variable "scheduler_invoke_role_arn" {
  description = "Role ARN EventBridge Scheduler assumes to invoke the watchdog Lambda (created in modules/iam per #238)"
  type        = string
  default     = ""
}

variable "hibernate_watchdog_gh_app_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the GitHub App credentials the watchdog uses to dispatch the hibernate/wake workflow"
  type        = string
  default     = ""
}

variable "watchdog_ecs_cluster_name" {
  description = "ECS cluster name the watchdog reads desiredCount from to determine actual state"
  type        = string
  default     = ""
}

variable "watchdog_ecs_service_name" {
  description = "ECS service name the watchdog reads desiredCount from to determine actual state"
  type        = string
  default     = ""
}

variable "watchdog_gh_repo" {
  description = "owner/repo the watchdog dispatches the hibernate/wake workflow in"
  type        = string
  default     = "risk-sentinel/sparc-iac"
}

variable "watchdog_gh_workflow" {
  description = "Workflow file name the watchdog dispatches (must accept action=wake|hibernate + environment inputs)"
  type        = string
  default     = "schedule-hibernate.yml"
}

variable "watchdog_metric_namespace" {
  description = "CloudWatch namespace for the watchdog drift-correction metric"
  type        = string
  default     = "SPARC/Hibernate"
}

variable "watchdog_schedule_expression" {
  description = "EventBridge Scheduler expression for the watchdog reconciliation tick"
  type        = string
  default     = "rate(5 minutes)"
}

# --- Image pin guard (#834) -------------------------------------------------

variable "enable_image_pin_guard" {
  description = "Deploy the image pin guard (Lambda + EventBridge Scheduler + alarms), which protects the images the ECS service runs from ECR lifecycle expiry (#834)"
  type        = bool
  default     = false
}

variable "image_pin_guard_role_arn" {
  description = "Execution role ARN for the image pin guard Lambda (created in AWS/IAM per #238)"
  type        = string
  default     = ""
}

variable "image_pin_guard_scheduler_role_arn" {
  description = "Role ARN EventBridge Scheduler assumes to invoke the image pin guard Lambda (created in AWS/IAM per #238)"
  type        = string
  default     = ""
}

variable "image_pin_guard_ecs_cluster_name" {
  description = "ECS cluster whose services the image pin guard protects"
  type        = string
  default     = ""
}

variable "image_pin_guard_ecs_service_names" {
  description = "ECS services whose current task definitions' images the guard protects"
  type        = list(string)
  default     = []
}

variable "image_pin_guard_tag_prefix" {
  description = "Tag prefix the guard adds to deployed images. Must match the ECR module's protected_tag_prefix."
  type        = string
  default     = ""
}

variable "image_pin_guard_retain_count" {
  description = "How many protected images per repository the ECR lifecycle policy keeps. Must match the ECR module's protected_retain_count; the guard alerts when a running image falls outside it."
  type        = number
  default     = 5
}

variable "image_pin_guard_metric_namespace" {
  description = "CloudWatch namespace for the UnprotectedPinnedImages metric. Must match the IAM role's PutMetricData condition."
  type        = string
  default     = ""
}

variable "image_pin_guard_schedule_expression" {
  description = "EventBridge Scheduler expression for the image pin guard's backstop run (UTC). The guard also runs on every completed ECS deployment (#840), which is what protects a new image; this schedule catches a missed deploy event and an image that has fallen outside the protected window."
  type        = string
  default     = "cron(0 6 ? * SUN *)"
}

variable "enable_s3_write_metrics" {
  description = "Build this module's part of the s3-write-metrics surface (#756). Matches the enable-per-function pattern already used here."
  type        = bool
  default     = false
}

variable "write_metrics_name_prefix" {
  description = "Name prefix for the s3-write-metrics function and its schedules."
  type        = string
  default     = ""
}

variable "write_metrics_role_arn" {
  description = "Execution role ARN, declared in AWS/IAM per #238."
  type        = string
  default     = ""
}

variable "write_metrics_bucket_name" {
  description = "Derived data bucket, owned by the s3 module."
  type        = string
  default     = ""
}

variable "write_metrics_glue_database" {
  description = "Glue database, owned by the glue module."
  type        = string
  default     = ""
}

variable "write_metrics_athena_workgroup" {
  description = "Athena workgroup, owned by the athena module."
  type        = string
  default     = ""
}

variable "write_metrics_rollup_table" {
  description = "Rollup table name the nightly job writes."
  type        = string
  default     = "daily_object_writes"
}

variable "write_metrics_report_queries" {
  description = "Saved queries rendered into the report."
  type        = list(string)
  default     = []
}

variable "write_metrics_enable_report" {
  description = "Render the s3-write-metrics HTML report on a schedule. The nightly rollup runs regardless; this only controls the report."
  type        = bool
  default     = true
}

variable "write_metrics_log_retention_days" {
  description = "CloudWatch log retention for the s3-write-metrics function. 365 minimum: the estate dispositions CKV_AWS_338 as remediated, so a shorter window here would regress that posture estate-wide. Distinct from the 90-day retention on the derived Parquet and reports, which is a storage-cost decision rather than an audit-retention one."
  type        = number
  default     = 365

  validation {
    condition     = var.write_metrics_log_retention_days >= 365
    error_message = "write_metrics_log_retention_days must be >= 365 (CKV_AWS_338 is remediated estate-wide)."
  }
}

variable "write_metrics_logs_kms_key_arn" {
  description = "CMK for that log group. Separate from the S3 key because the key policy must grant logs.<region>.amazonaws.com — reusing the S3 key without that grant fails the apply."
  type        = string
  default     = null
}

variable "write_metrics_rollup_schedule" {
  description = "Schedule for the nightly Athena rollup."
  type        = string
  default     = "cron(20 3 * * ? *)"
}

variable "write_metrics_report_schedule" {
  description = "Schedule for the report render."
  type        = string
  default     = "cron(0 4 * * ? *)"
}

variable "write_metrics_timeout_seconds" {
  description = "Timeout for the s3-write-metrics function. Athena calls are polled, so this bounds the wait rather than the query."
  type        = number
  default     = 600
}

variable "write_metrics_lookback_days" {
  description = "Trailing days re-rolled every night. CloudTrail delivery lags up to ~15 minutes and straddles UTC midnight, so a single-pass yesterday-only job silently loses events."
  type        = number
  default     = 2
}

variable "write_metrics_report_window_days" {
  description = "Days of rollup the rendered report covers."
  type        = number
  default     = 14
}
