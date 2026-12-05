##########################
# General
##########################

variable "hibernate" {
  description = "Hibernate mode: destroys compute (ECS, ALB, NAT, ElastiCache) but keeps data (RDS, S3, Secrets, KMS, VPC)"
  type        = bool
  default     = false
}

variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Project name used in resource naming"
  type        = string
  default     = "sparc"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod"
  }
}

variable "dev_team" {
  description = "Owning team — governance DevTeam tag (#445)"
  type        = string
  default     = "Risk-Sentinel DevSecOps"
}

variable "boundary" {
  description = "Authorization/security boundary name — governance Boundary tag (CA-3; #445)"
  type        = string
  default     = "Risk-Sentinel"
}

variable "cloud_account" {
  description = "AWS account ID — governance CloudAccount tag (#445). Set per-env in tfvars; a data source here would cycle the provider default_tags."
  type        = string
  default     = ""
}

# #445 Phase 2 — per-deploy release provenance (set by deploy.yml/deploy-on-merge.yml)
variable "release_date" {
  description = "Release/deploy timestamp (CI; ReleaseDate task-def tag)"
  type        = string
  default     = ""
}

variable "release_notes" {
  description = "Release notes URL (CI; ReleaseNotes task-def tag)"
  type        = string
  default     = ""
}

variable "released_by" {
  description = "Identity that triggered the release (CI github.actor; ReleasedBy task-def tag)"
  type        = string
  default     = ""
}

# #632 — provenance of the applied commit. Every apply path must set this: it is
# what lets an evidence check answer "is the SSP current for what is running".
# Blank on a running task definition means the revision was registered by a path
# that does not stamp provenance, which is the defect #632 exists to close.
variable "deployed_sha" {
  description = "Git SHA of the commit applied to produce this deployment (CI github.sha; DeployedSha task-def tag). Recorded in the SSP system-implementation inventory so evidence freshness is checkable against what is actually deployed."
  type        = string
  default     = ""
}

##########################
# Networking
##########################

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets"
  type        = list(string)
  default     = ["10.0.10.0/24", "10.0.11.0/24"]
}

variable "availability_zones" {
  description = "Availability zones to use"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

##########################
# ECR
##########################

variable "create_ecr" {
  description = "Create an ECR repository for SPARC images"
  type        = bool
  default     = true
}

variable "ecr_image_tag_mutability" {
  description = "ECR image tag mutability (MUTABLE or IMMUTABLE)"
  type        = string
  default     = "IMMUTABLE"
}

variable "ecr_max_image_count" {
  description = "Maximum number of images to retain in ECR"
  type        = number
  default     = 30
}

##########################
# Container / ECS
##########################

variable "sparc_image" {
  description = "Full SPARC app image URL. Leave empty to auto-derive from ECR: {ecr_repo_url}:{sparc_image_tag}"
  type        = string
  default     = ""
}

variable "cpu_architecture" {
  description = "CPU architecture for Fargate tasks (X86_64 or ARM64)"
  type        = string
  default     = "ARM64"
}

variable "sparc_image_tag" {
  description = "SPARC app image tag to deploy (used when sparc_image is empty and ECR is created)"
  type        = string
  default     = "latest"
}

variable "nginx_image" {
  description = "Full NGINX sidecar image URL. Leave empty to auto-derive from ECR."
  type        = string
  default     = ""
}

variable "nginx_image_tag" {
  description = "NGINX image tag (used when nginx_image is empty and ECR is created)"
  type        = string
  default     = "latest"
}

variable "container_port" {
  description = "Port the container listens on"
  type        = number
  default     = 8080
}

variable "task_cpu" {
  description = "CPU units for the ECS task (256, 512, 1024, 2048, 4096)"
  type        = number
  default     = 256
}

variable "task_memory" {
  description = "Memory (MiB) for the ECS task"
  type        = number
  default     = 512
}

variable "desired_count" {
  description = "Number of ECS tasks to run"
  type        = number
  default     = 2
}

variable "health_check_grace_period_seconds" {
  description = "Grace period in seconds before ALB starts marking new ECS tasks as unhealthy. Needs to cover Rails boot + data migrations + seeding + puma start. Default 300s based on v1.8.0's PromoteCdefBackMatterImports migration timing observed during the v1.8.1 deploy (sparc-iac#322). Bump if a future release introduces a slower migration."
  type        = number
  default     = 300
}

variable "ecs_cluster_name" {
  description = "ECS cluster name (defaults to {project}-{env})"
  type        = string
  default     = ""
}

variable "ecs_service_name" {
  description = "ECS service name (defaults to {project}-{env})"
  type        = string
  default     = ""
}

variable "task_family" {
  description = "ECS task definition family name (defaults to {project}-{env})"
  type        = string
  default     = ""
}

##########################
# ALB / HTTPS / ACM
##########################

variable "certificate_arn" {
  description = "ACM certificate ARN for HTTPS (ignored if create_certificate = true)"
  type        = string
  default     = ""
}

variable "create_certificate" {
  description = "Provision an ACM certificate via DNS validation (requires hosted_zone_id and domain_name)"
  type        = bool
  default     = false
}

variable "certificate_san" {
  description = "Subject alternative names for the ACM certificate"
  type        = list(string)
  default     = []
}

variable "health_check_path" {
  description = "Health check path for the ALB target group (NGINX responds at /nginx-health)"
  type        = string
  default     = "/nginx-health"
}

##########################
# Route 53 / DNS
##########################

variable "hosted_zone_id" {
  description = "Route 53 hosted zone ID for DNS records and ACM validation (leave empty to skip)"
  type        = string
  default     = ""
}

variable "domain_name" {
  description = "Fully qualified domain name for the application (e.g. sparc.example.com)"
  type        = string
  default     = ""
}

##########################
# S3 (ActiveStorage)
##########################

variable "s3_bucket_name" {
  description = "S3 bucket name for SPARC uploads in greenfield mode (defaults to {project}-{env}-uploads). Ignored when create_uploads_bucket = false; in BYO mode the bucket name comes from existing_uploads_bucket_name."
  type        = string
  default     = ""
}

# ---------------------------------------------------------------------------
# BYO uploads bucket toggle (sparc-iac#310)
# ---------------------------------------------------------------------------

variable "create_uploads_bucket" {
  description = "When true (default), sparc-iac creates and manages the SPARC uploads bucket with the full security baseline. When false, sparc-iac uses an existing same-account bucket whose name is given in existing_uploads_bucket_name. S3 access logging on the uploads bucket is auto-disabled in BYO mode (we can't configure bucket-level settings on a bucket we don't own)."
  type        = bool
  default     = true
}

variable "existing_uploads_bucket_name" {
  description = "Name of an externally-managed S3 bucket to use when create_uploads_bucket = false. Must be in the same AWS account as the SPARC deployment; cross-account BYO is not supported in this version. Operator owns the bucket's security baseline (encryption, versioning, PAB, TLS-deny, lifecycle); sparc-validate continues to audit drift on whatever bucket SPARC consumes."
  type        = string
  default     = ""
}

##########################
# KMS (Customer-Managed Keys)
##########################

variable "enable_cmk" {
  description = "Enable customer-managed KMS keys (for FedRAMP Moderate/High, DoD IL4/IL5)"
  type        = bool
  default     = false
}

variable "kms_deletion_window" {
  description = "KMS key deletion waiting period in days (7-30)"
  type        = number
  default     = 30
}

##########################
# Auto-Scaling
##########################

variable "enable_ecs_exec" {
  description = "Enable ECS Exec (SSM) for interactive container access. Disable for 3PAO readiness (AC-17, CM-7)."
  type        = bool
  default     = false
}

variable "enable_db_scanner_role" {
  description = "Provision the sparc-validate DB-scanner IAM role (#184). Default true as of SPARC v1.3.0 — IAM role is always-safe to provision (no runtime cost, scoped to a single dbuser ARN). The inspec_scanner DB user must still be created via AWS/ECS/scripts/create-inspec-scanner-user.sh before sparc-validate can actually authenticate."
  type        = bool
  default     = true
}

variable "enable_aws_config_evidence_for_sparc_validate" {
  description = "Grant the sparc-validate-scanner role read-only AWS Config permissions so it can call `saf convert aws_config2hdf` and produce HDF artefacts from the conformance pack evaluations sparc-iac provisions (#226). Companion to sparc-validate#2. No-op when enable_scanner_role on the iam module is false. Default false until sparc-validate#2 ships and the consumer side is ready."
  type        = bool
  default     = false
}

variable "enable_ecr_pull_for_sparc_validate" {
  description = "Grant the sparc-validate-scanner role ECR pull permissions on SPARC's ECR repos so cinc-auditor can run image-level audits via `docker://` target (sparc-validate cis-docker / cis-nginx). Pull statement is resource-scoped to <project>-<environment>-* ECR repos. No-op when enable_scanner_role on the iam module is false. Default false; opt-in per environment via env tfvars."
  type        = bool
  default     = false
}

variable "enable_artifacts_read_for_sparc_validate" {
  description = "Grant the sparc-validate-scanner role read-only access to compliance attestation evidence (attestations/* + leveraged-systems/* prefixes) in the security-artifacts bucket (#278, companion to sparc-validate#115). No-op when enable_scanner_role on the iam module is false. Default false; opt-in per environment via env tfvars when the consumer ships."
  type        = bool
  default     = false
}

variable "scanner_extra_service_reads" {
  description = "Additional AWS services to grant the sparc-validate-scanner role read-only access (Describe*/List*/Get*). For services that sparc-validate's profiles cover but that SPARC doesn't operate today — opt in if you want concrete scan results instead of attestation skips (#234). Default empty list = no behavior change. Valid: workspaces-web, appstream, workdocs, cassandra, keyspaces, memorydb, timestream, simspaceweaver, lightsail, apprunner."
  type        = list(string)
  default     = []
}

variable "enable_db_scanner_runner" {
  description = "Provision the ephemeral VPC runner module (#188 + #190) that sparc-validate's workflow scales on demand for DB compliance scans. Zero idle cost (ASG min=0); ~$0.005 per scan. Default true as of SPARC v1.3.0 — depends on enable_db_scanner_role and on the operator populating the GitHub App credentials secret post-apply per docs/dev/db_scanner.md (without that, scale-up bootstrap fails closed)."
  type        = bool
  default     = true
}

variable "enable_cis_rhel9_runner" {
  description = "Provision the cis-rhel-9 exec-validation test instance (#351): a RHEL-9, SSM-only, scale-to-0 ASG for running the cis-rhel-9 cinc profile against a real RHEL-9 host. On-demand up/down via .github/workflows/cis-rhel9-runner.yml; auto-offs at 9pm Central via an on-instance timer. Zero idle cost. Test-only (not the prod scan matrix) — default false; set true per environment to provision the ASG at desired=0."
  type        = bool
  default     = false
}

variable "cis_rhel9_runner_ami_id" {
  description = "Pinned RHEL-9 arm64 AMI for the cis-rhel-9 test instance (#351). Empty = resolve Red Hat's most_recent RHEL-9 arm64."
  type        = string
  default     = ""
}

variable "cis_rhel9_runner_instance_type" {
  description = "Instance type for the cis-rhel-9 test instance (arm64)."
  type        = string
  default     = "t4g.small"
}

variable "enable_cis_rhel9_golden_ami" {
  description = "Provision the self-service packer build identities for the cis-rhel-9 golden AMI (#368 Phase 1b): an OIDC build role + an SSM build-instance profile, created via the deploy role's existing sparc-* IAM grants (NO bootstrap/oidc change). The AMI itself is built by .github/workflows/cis-rhel9-golden-ami.yml (packer: LVM /var //var/tmp //home + ansible-lockdown RHEL9-CIS L1) and pinned via cis_rhel9_runner_ami_id. Default false."
  type        = bool
  default     = false
}

variable "enable_container_build_sign_publisher" {
  description = "Provision the container-build-sign-publisher OIDC role (#381): a dedicated identity assumable only by risk-sentinel/container-build-sign on nginx release tags (refs/tags/nginx-v*) to push the signed nginx image to the existing example-nginx ECR repo. Push-only, scoped to that one repo; isolated from the sparc-iac-github-actions deploy role. Created via the deploy role's existing sparc-* IAM grants (NO bootstrap/oidc change). After apply, set the role ARN as the CONTAINER_BUILD_SIGN_ARN secret on container-build-sign. Default false."
  type        = bool
  default     = false
}

variable "enable_container_build_sign_sca_emit" {
  description = "Provision the container-build-sign-sca-emit OIDC role (#399): a dedicated identity assumable by risk-sentinel/container-build-sign on refs/heads/main (scheduled/dispatch) to read published images' cosign SBOM attestations (ECR read-only on nginx/vulcan/heimdall2) and write the org SCA rollup to s3://<artifacts-bucket>/sca/container-build-sign/*. Includes a ViaService-scoped KMS grant pre-positioned for the #145 CMK migration. Created via the deploy role's existing sparc-* IAM grants (NO bootstrap/oidc change). After apply, set the role ARN as the SCA_EMIT_ROLE_ARN secret on container-build-sign. Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_validate_sca_emit" {
  description = "Provision the sparc-validate-sca-emit OIDC role (sparc-validate#202): a dedicated identity assumable by risk-sentinel/sparc-validate to write its CycloneDX SBOM (own Ruby Gemfile.lock + InSpec/cinc profile deps) to the org SCA rollup at s3://<artifacts-bucket>/sca/sparc-validate/*. Write-only on that one prefix; NO ECR. ViaService-scoped KMS grant pre-positioned for #145. In-grant (NO bootstrap/oidc change). After apply, hand the role ARN to sparc-validate as a repo secret for its producer workflow (sparc-validate#202). Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_app_ci" {
  description = "Provision the sparc-app-ci OIDC role (#482): a dedicated least-privilege identity for risk-sentinel/sparc app CI. Push example + validate/pull sparc-ci-runner & sparc-auditor; prefix-scoped evidence writes to your-security-artifacts-bucket (NOT bucket-wide) + ViaService KMS. Replaces sparc's ride on ci-execute (sparc#545). In-grant (NO bootstrap/oidc change). After apply, hand the role ARN to sparc as the SPARC_APP_CI_ARN repo secret. Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_app_sca_emit" {
  description = "Provision the sparc-app-sca-emit OIDC role (#521): splits the S3 evidence/SCA emit out of sparc-app-ci into its own identity, for parity with the other repos' *-sca-emit roles. Write-only prefix-scoped puts (sca/sparc/*, sonarqube/sparc/*, latest/pipeline-*, */*/app/*) + ListBucket + ViaService KMS; trust mirrors sparc-app-ci. In-grant (NO bootstrap/oidc change). Phase 1 additive — sparc-app-ci keeps its S3 statements until the sparc consumer cuts over. After apply, hand the role ARN to sparc as the SPARC_APP_SCA_EMIT_ARN repo secret. Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_validate_discovery" {
  description = "Provision the sparc-validate-discovery OIDC role (#520 / sparc-validate#242): a dedicated least-privilege Mode-B inventory role, separate from the profile-scanner. List/Describe enumeration only (no deep reads, no data access); trust mirrors sparc-validate's other OIDC roles. In-grant (NO bootstrap/oidc change). Mode B is opt-in/experimental. After apply, hand the role ARN to sparc-validate as the VALIDATE_DISCOVERY_ROLE_ARN secret. Default false."
  type        = bool
  default     = false
}

variable "evidence_boundaries" {
  description = "Authorization-boundary segments of the canonical #537 evidence layout (s3://<artifacts-bucket>/<boundary>/<date|latest>/<repo>/<source>/) that in-boundary producers may write under. A LIST because #715 grants `sparc` and `risk-sentinel` simultaneously so the estate is never mid-flip: producers keep writing to `sparc` until the EVIDENCE_BOUNDARY org variable is flipped, and both are accepted throughout. Feeds the emit-role scopes (modules/../AWS/IAM) and the artifacts-bucket SSE-KMS deny (modules/logging). Transitional — `sparc` is removed at #715 step 4 once every producer is confirmed on the new prefix. sparc-horizon is NOT governed by this: it sits above the SPARC boundary and is scoped to risk-sentinel only."
  type        = list(string)
  default     = ["sparc", "risk-sentinel"]
}

variable "enable_sparc_horizon_emit" {
  description = "Provision the sparc-horizon-emit OIDC role (#715): a dedicated identity for risk-sentinel/sparc-horizon, the first producer that sits ABOVE the SPARC authorization boundary. Write-scoped to risk-sentinel/*/sparc-horizon/* only — deliberately NOT granted the sparc/* prefix the in-boundary producers hold through the #715 transition. In-grant (no bootstrap/oidc change). Emits 403 until EVIDENCE_BOUNDARY resolves to risk-sentinel for that repo, which is the intended failure rather than a silent wrong-boundary write. Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_horizon_publish" {
  description = "Provision the sparc-horizon-publish OIDC role (#856): risk-sentinel/sparc-horizon releases its own image and pushes it to the `sparc-horizon` ECR repository with this role, and nothing else (no S3, no other repository). Trusts the release job's `environment:production` subject (both GitHub subject forms) and `v*` tags. The environment's settings in sparc-horizon (tag-only deployment rule, required reviewers) are part of the control. In-grant (no bootstrap/oidc change). Default false."
  type        = bool
  default     = false
}

variable "enable_sparc_iac_sca_emit" {
  description = "Provision the sparc-iac-sca-emit OIDC role (#432): a dedicated identity assumable by risk-sentinel/sparc-iac to write its SonarQube-HDF evidence to s3://<artifacts-bucket>/sonarqube/sparc-iac/*. Write-only on that one prefix; NO ECR. ViaService KMS. In-grant (NO bootstrap/oidc change). After apply, hand the role ARN to sparc-iac as the IAC_EMIT_ROLE_ARN secret. Default false."
  type        = bool
  default     = false
}

variable "enable_container_build_sign_sca_aggregate" {
  description = "Provision the container-build-sign-sca-aggregate OIDC role (#434): a dedicated identity assumable by risk-sentinel/container-build-sign on refs/heads/main (scheduled/dispatch) to READ every producer's SBOM under s3://<artifacts-bucket>/sca/* and PUBLISH the rollup to sca/_rollup/*. Read-all + write-rollup; separate from the write-own-prefix -sca-emit role (least privilege). ViaService-scoped KMS grant pre-positioned for #145. In-grant (NO bootstrap/oidc change). After apply, set the role ARN as the SCA_AGGREGATE_ROLE_ARN secret on container-build-sign. Default false."
  type        = bool
  default     = false
}

variable "enable_profile_scan" {
  description = "Provision the per-repository READ-ONLY profile scan OIDC roles (#767) for the aws:// profile repositories' self-test: SecurityAudit + ViewOnlyAccess + InSpec extras, trust pinned on repository_owner_id + repository_id. In-grant (NO bootstrap/oidc change — names stay under sparc-*). After apply, hand each ARN to its repository as <REPO>_SCAN_ARN. Default false."
  type        = bool
  default     = false
}

variable "enable_profile_emit" {
  description = "Provision the per-repository profile-emit OIDC roles (#651): one identity per profile-baseline repository, each assumable only by that repository and each able to write ONLY its own canonical #537 prefix s3://<artifacts-bucket>/<boundary>/*/<repo>/*. Write-only, ViaService KMS, no ListBucket / cross-prefix read. One role per repo rather than one shared: an OIDC role has no credential material to rotate, for_each removes trust drift, and per-repo identities give CloudTrail attribution plus intra-fleet isolation (a shared role could overwrite another repo's evidence). In-grant (NO bootstrap/oidc change — role names stay under the sparc-* prefix the CI grant is scoped to). After apply, hand each ARN to its repository as <REPO>_EMIT_ARN. Default false."
  type        = bool
  default     = false
}

variable "enable_evidence_reader" {
  description = "Provision the evidence-reader OIDC roles (#651, dev-sec-ops-baseline#10): one identity per control-plane repository (sparc-validate, dev-sec-ops-baseline) assumable on refs/heads/main to LIST, READ and DECRYPT across the whole canonical evidence key space, answering 'did this scan run and leave current evidence'. ListBucket is prefix-scoped to <boundary>/*; kms:Decrypt is required because the bucket is SSE-KMS and GetObject alone fails as a misleading AccessDenied. Separate roles per caller so CloudTrail attributes which control plane read what. In-grant (NO bootstrap/oidc change). After apply, set each ARN as <REPO>_EVIDENCE_READER_ARN on its repository (per-repo names — org-level secrets share one namespace, so a single EVIDENCE_READER_ARN could not carry both). Default false."
  type        = bool
  default     = false
}

variable "enable_ci_chain" {
  description = "Stand up the ci-trust → ci-execute role-assumption chain in AWS/IAM/ (#316 Phase 1, step 2): a near-powerless OIDC trust role that only assumes a bounded execute role holding the deploy policies, replacing the single broad sparc-iac-github-actions identity. Workflows cut over in Phase 2; the old role is retired in Phase 3. NOTE: the deploy role's iam:*PermissionsBoundary grant (bootstrap/oidc/policy.tf) must be applied before the first ECS apply that creates ci-execute. Default false."
  type        = bool
  default     = false
}

variable "enable_admin_rotation" {
  description = "Provision the admin-credentials rotation Lambda (#151 / #195 / #197) and wire it into Secrets Manager native rotation. Default true as of SPARC v1.3.0 (which ships POST /api/admin/refresh_credentials, bootstrap_admin reconcile, SparcKeyDerivation, and the sparc:rotate_admin_credentials rake). Without the operator populating the rotation-lambda-token secret post-apply, the first scheduled rotation will 503 — see docs/dev/admin_rotation.md."
  type        = bool
  default     = true
}

variable "admin_rotation_period_days" {
  description = "Days between automatic admin-credentials rotations. Default 30 per IA-5(1) baseline."
  type        = number
  default     = 30
}

# ============================================================================
# Upload size limits + rate limiting (sparc v1.7.1 / sparc-iac #280)
# Explicitly set in tfvars rather than relying on app-side defaults — tuning
# is a tfvars change, not a redeploy of a new image.
# Reverse-proxy body cap (AWS/ECS/nginx/nginx.conf client_max_body_size) must
# stay >= sparc_max_upload_mb + ~10 MB headroom. Current: 110m (matches
# sparc_max_upload_mb = 100 + 10m headroom).
# ============================================================================

# ============================================================================
# Processing-stuck bailout (sparc v1.7.2 / sparc-iac #289)
# ============================================================================

# ============================================================================
# Deferred data migrations (sparc v1.8.3 / sparc-iac #327)
# ============================================================================

variable "enable_guardduty" {
  description = "Enable GuardDuty with ECS Runtime Monitoring for container threat detection (SI-4, IR-4)"
  type        = bool
  default     = true
}

# --- SES email handling (#528) ---------------------------------------------
variable "enable_ses_email" {
  description = "Provision SES email handling for var.ses_domain_name (#528): domain identity + DKIM + custom MAIL FROM + Route53 records (Phase 1). Phases 2-3 add the inbound S3 bucket, receipt rule, forwarder Lambda, and send-as SMTP. Default false; enable in prod once the Route53 zone exists."
  type        = bool
  default     = false
}

variable "ses_domain_name" {
  description = "Email domain to configure in SES (#528). Must have a Route53 hosted zone in this account."
  type        = string
  default     = "example.com"
}

variable "ses_dmarc_rua" {
  description = "Address that receives DMARC aggregate reports for the SES email domain (#528)."
  type        = string
  default     = ""
}

variable "enable_autoscaling" {
  description = "Enable ECS service auto-scaling"
  type        = bool
  default     = false
}

variable "autoscaling_min_tasks" {
  description = "Minimum number of ECS tasks when auto-scaling"
  type        = number
  default     = 2
}

variable "autoscaling_max_tasks" {
  description = "Maximum number of ECS tasks when auto-scaling"
  type        = number
  default     = 10
}

variable "autoscaling_cpu_target" {
  description = "Target CPU utilization for scaling (percent)"
  type        = number
  default     = 70
}

variable "autoscaling_requests_target" {
  description = "Target ALB requests per target for scaling"
  type        = number
  default     = 1000
}

##########################
# RDS Proxy
##########################

variable "enable_rds_proxy" {
  description = "Enable RDS Proxy for connection pooling"
  type        = bool
  default     = false
}

variable "rds_proxy_max_connections_percent" {
  description = "Max DB connections as percentage of RDS max"
  type        = number
  default     = 50
}

##########################
# GitHub / GitLab OAuth Secrets
##########################

variable "sparc_github_client_secret" {
  description = "GitHub OAuth client secret (passed via CI secret)"
  type        = string
  default     = ""
  sensitive   = true
}

variable "sparc_gitlab_client_secret" {
  description = "GitLab OAuth client secret (passed via CI secret)"
  type        = string
  default     = ""
  sensitive   = true
}

##########################
# Admin / Break-Glass
##########################

variable "admin_email" {
  description = "Admin email for break-glass login and SMTP sender (e.g. admin@risk-sentinel-sparc.org)"
  type        = string
  default     = ""
}

variable "break_glass_principal_arn" {
  description = "IAM principal ARN allowed to assume the break-glass role (empty to skip)"
  type        = string
  default     = ""
}

##########################
# Redis (ElastiCache)
##########################

variable "enable_redis" {
  description = "Create ElastiCache Redis cluster (disable to save ~$12/month if not using background jobs)"
  type        = bool
  default     = true
}

variable "redis_node_type" {
  description = "ElastiCache node type for Redis"
  type        = string
  default     = "cache.t3.micro"
}

variable "redis_num_cache_nodes" {
  description = "Number of Redis cache nodes"
  type        = number
  default     = 1
}

variable "redis_engine_version" {
  description = "Redis engine version"
  type        = string
  default     = "7.1"
}

##########################
# RDS
##########################

variable "db_name" {
  description = "Name of the PostgreSQL database"
  type        = string
  default     = "sparc"
}

variable "db_username" {
  description = "Master username for the RDS instance"
  type        = string
  default     = "sparc_admin"
}

variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t3.micro"
}

variable "db_allocated_storage" {
  description = "Allocated storage in GB for RDS"
  type        = number
  default     = 20
}

variable "db_engine_version" {
  description = "PostgreSQL engine version"
  type        = string
  default     = "15.17"
}

variable "db_multi_az" {
  description = "Enable Multi-AZ deployment for RDS"
  type        = bool
  default     = false
}

variable "db_skip_final_snapshot" {
  description = "Skip final snapshot when destroying the RDS instance"
  type        = bool
  default     = true
}

variable "db_backup_retention_period" {
  description = "Number of days to retain automated RDS backups (0 disables)"
  type        = number
  default     = 7
}

##########################
# Domain Redirect (optional)
##########################

variable "redirect_domain_name" {
  description = "Optional old domain to 301-redirect to domain_name (e.g., sparc.example.net → sparc.example.com). Empty string disables."
  type        = string
  default     = ""
}

variable "redirect_hosted_zone_id" {
  description = "Hosted zone ID for the redirect domain. Required when redirect_domain_name is set."
  type        = string
  default     = ""
}

##########################
# SPARC Application
##########################

variable "sparc_app_url" {
  description = "SPARC application URL (auto-derived from domain_name or ALB DNS if empty)"
  type        = string
  default     = ""
}

##########################
# SPARC Authentication
##########################

##########################
# SPARC OIDC / OAuth2
##########################

variable "sparc_oidc_client_secret" {
  description = "OIDC client secret"
  type        = string
  default     = ""
  sensitive   = true
}

variable "sparc_oidc_redirect_uri" {
  description = "OIDC redirect URI (defaults to {sparc_app_url}/auth/oidc/callback)"
  type        = string
  default     = ""
}

##########################
# SPARC GitHub / GitLab OAuth
##########################

##########################
# SPARC API Auth
##########################

##########################
# SPARC LDAP
##########################

variable "sparc_ldap_bind_password" {
  description = "LDAP bind password"
  type        = string
  default     = ""
  sensitive   = true
}

##########################
# SPARC SMTP
##########################

variable "sparc_smtp_username" {
  description = "SMTP username"
  type        = string
  default     = ""
}

variable "sparc_smtp_password" {
  description = "SMTP password"
  type        = string
  default     = ""
  sensitive   = true
}

##########################
# SPARC User Lifecycle
##########################

##########################
# SPARC Logging
##########################

##########################
# SPARC Consent Banner
##########################

##########################
# SPARC Docker Seeds
##########################

##########################
# SPARC Service Accounts
##########################

##########################
# SNS Notifications
##########################

variable "alarm_emails" {
  description = "Email addresses for CloudWatch alarm notifications"
  type        = list(string)
  default     = []
}

##########################
# CloudWatch / Monitoring
##########################

variable "flow_log_retention_days" {
  description = "Retention period for VPC flow logs (days)"
  type        = number
  default     = 30
}

variable "ecs_cpu_threshold" {
  description = "ECS CPU utilization alarm threshold (percent)"
  type        = number
  default     = 80
}

variable "ecs_memory_threshold" {
  description = "ECS memory utilization alarm threshold (percent)"
  type        = number
  default     = 80
}

variable "alb_5xx_threshold" {
  description = "ALB 5xx error count alarm threshold (per 5 min)"
  type        = number
  default     = 10
}

variable "alb_latency_threshold" {
  description = "ALB target response time alarm threshold (seconds)"
  type        = number
  default     = 5
}

variable "rds_cpu_threshold" {
  description = "RDS CPU utilization alarm threshold (percent)"
  type        = number
  default     = 80
}

variable "rds_free_storage_threshold" {
  description = "RDS free storage alarm threshold (bytes, default 1GB)"
  type        = number
  default     = 1073741824
}

variable "redis_cpu_threshold" {
  description = "ElastiCache CPU utilization alarm threshold (percent)"
  type        = number
  default     = 80
}

variable "redis_memory_threshold" {
  description = "ElastiCache memory usage alarm threshold (percent)"
  type        = number
  default     = 80
}

##########################
# Secret Rotation
##########################

variable "enable_secret_rotation" {
  description = "Enable automatic RDS master password rotation via Secrets Manager"
  type        = bool
  default     = true
}

variable "rotation_schedule_days" {
  description = "Days between RDS password rotations"
  type        = number
  default     = 30
}

##########################
# App Secret Monitoring
##########################

variable "enable_app_secret_alarm" {
  description = "Enable CloudTrail + alarm for app-secrets access"
  type        = bool
  default     = true
}

##########################
# Heimdall Lite
##########################

variable "enable_heimdall" {
  description = "Deploy MITRE Heimdall Lite for security scan visualization"
  type        = bool
  default     = true
}

variable "heimdall_image" {
  description = "Full Heimdall image URL. Leave empty to auto-derive from heimdall_image_repo:heimdall_image_tag"
  type        = string
  default     = ""
}

variable "heimdall_image_repo" {
  description = "Heimdall ECR repository URL (used when heimdall_image is empty). No default — adopters provide their own ECR registry; we set the prod value in envs/prod/terraform.tfvars."
  type        = string
  default     = ""

  # Guardrail (#270, sub-item 3): the default was emptied so the public template
  # ships clean. Without this validation, a forgotten `-var-file=envs/prod/terraform.tfvars`
  # would produce locals.resolved_heimdall_image = ":vX.Y.Z" (malformed URI) and
  # silently plan a broken ECS task def. Validation fails at plan time with a
  # clear message instead.
  validation {
    condition     = !var.enable_heimdall || var.heimdall_image != "" || var.heimdall_image_repo != ""
    error_message = "When var.enable_heimdall = true, either var.heimdall_image (full image URL override) or var.heimdall_image_repo (ECR repo URL, combined with heimdall_image_tag) must be set. Both are currently empty — likely a missing -var-file=envs/<env>/terraform.tfvars."
  }
}

variable "heimdall_image_tag" {
  description = "Heimdall image tag (used when heimdall_image is empty)"
  type        = string
  default     = "latest"
}

variable "heimdall_domain_name" {
  description = "Domain for Heimdall (e.g. heimdall.example.com)"
  type        = string
  default     = "heimdall.example.com"
}

variable "heimdall_github_client_secret" {
  description = "GitHub OAuth client secret for Heimdall"
  type        = string
  default     = ""
  sensitive   = true
}

variable "heimdall_oidc_client_secret" {
  description = "OIDC client secret for Heimdall"
  type        = string
  default     = ""
  sensitive   = true
}

##########################
# SPARC DISA CCI
##########################

# ---------------------------------------------------------------------------
# AWS Labs CDEF runtime ingestion — sparc PR #469 / sparc-iac #248
#
# SPARC v1.6.2 adds runtime ingestion of OSCAL Component Definitions from
# awslabs/oscal-content-for-aws-services into SPARC's CdefDocument catalog.
# Opt-in via SPARC_AWS_LABS_CDEF_ENABLED=true (master switch — defaulting on
# for connected environments; air-gapped tenants set false in their env).
# ---------------------------------------------------------------------------

variable "sparc_aws_labs_cdef_refresh_interval_days" {
  description = "How often the AWS Labs CDEF refresh job runs, in days. Clamped to 1..90 by SPARC at runtime. Default 7 (weekly) avoids log noise; AWS Labs content changes on the order of weeks."
  type        = number
  default     = 7

  validation {
    condition     = var.sparc_aws_labs_cdef_refresh_interval_days >= 1 && var.sparc_aws_labs_cdef_refresh_interval_days <= 90
    error_message = "sparc_aws_labs_cdef_refresh_interval_days must be between 1 and 90 (matches SPARC's runtime clamp)."
  }
}

variable "sparc_aws_labs_github_token" {
  description = "Optional GitHub fine-grained PAT for the AWS Labs CDEF source client (#254). When populated in Secrets Manager (example/app-secrets JSON key), raises the unauthenticated 60 req/hr GitHub API limit to 5000 req/hr — needed because the v1.6.4 bootstrap-on-first-deploy (#252) fires on every container start and the prod NAT IP shares the unauth quota with other outbound traffic. Default empty: terraform doesn't write a real value here (the `ignore_changes` lifecycle on app-secrets keeps CI-driven values from being clobbered, per #241). Operator populates the actual PAT in Secrets Manager out of band. Scope the PAT to `awslabs/oscal-content-for-aws-services` with Contents:Read only."
  type        = string
  default     = ""
  sensitive   = true
}

# --- SES email forward (#528 Phase 2) ---
variable "enable_ses_forwarder" {
  description = "Provision the SES inbound store + receipt rule + forwarder Lambda (#528 Phase 2). Requires enable_ses_email."
  type        = bool
  default     = false
}

variable "ses_recipients" {
  description = "Recipient addresses the SES receipt rule matches (the example.com addresses to forward). #528"
  type        = list(string)
  default     = []
}

variable "ses_from_address" {
  description = "Verified domain address the forwarder re-sends as; Reply-To keeps the original sender. #528"
  type        = string
  default     = ""
}

variable "ses_destinations" {
  description = "Personal addresses the forwarder delivers to (#528)."
  type        = list(string)
  default     = []
}

variable "enable_ses_smtp" {
  description = "Provision the SES SMTP send-as IAM user for mail-client send-as (#528 Phase 3)."
  type        = bool
  default     = false
}

variable "ses_smtp_key_generation" {
  description = "Rotation handle for the SES SMTP access key (#792): the date (YYYY-MM-DD) the current key was issued. Changing it replaces the key on the next apply; the old SMTP password stops working when that apply finishes, and the new one is read with: terraform output -raw ses_smtp_password"
  type        = string
  default     = ""

  validation {
    condition     = var.ses_smtp_key_generation == "" || can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.ses_smtp_key_generation))
    error_message = "ses_smtp_key_generation must be empty or a date in YYYY-MM-DD form."
  }
}

variable "enable_ses_app_smtp" {
  description = "Provision an SES SMTP IAM user for SPARC's own outgoing mail and store its credential in the smtp-credentials secret (#816). It may send only as ses_from_address. The task definition must read SPARC_SMTP_USERNAME and SPARC_SMTP_PASSWORD from the smtp_secret_arn template variable."
  type        = bool
  default     = false
}

variable "ses_app_smtp_key_generation" {
  description = "Rotation handle for the app's SES SMTP access key (#816): the date (YYYY-MM-DD) the current key was issued. Changing it replaces the key and updates the smtp-credentials secret on the next apply; running tasks use the new password from their next start."
  type        = string
  default     = ""

  validation {
    condition     = var.ses_app_smtp_key_generation == "" || can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.ses_app_smtp_key_generation))
    error_message = "ses_app_smtp_key_generation must be empty or a date in YYYY-MM-DD form."
  }
}

# --- WAF (#578) ---
variable "enable_waf" {
  description = "Attach an AWS WAFv2 web ACL to the public ALB (SC-7/SI-4 edge protection)."
  type        = bool
  default     = false
}

variable "waf_block_mode" {
  description = "WAF enforcement: false = COUNT (observe only, safe first deploy), true = BLOCK. Flip to true after reviewing COUNT-mode matches."
  type        = bool
  default     = false
}

variable "waf_rate_limit" {
  description = "WAF rate-based rule: max requests per 5-minute window per source IP."
  type        = number
  default     = 2000
}

# --- Hibernate/Wake watchdog (#573) ----------------------------------------

variable "enable_hibernate_watchdog" {
  description = "Deploy the hibernate/wake desired-state watchdog (Lambda + EventBridge Scheduler + IAM roles + alarms + GitHub App secret shell). Runs alongside the existing GitHub crons in Phase 1 (#573)."
  type        = bool
  default     = false
}

# --- Image pin guard (#834) -------------------------------------------------

variable "enable_image_pin_guard" {
  description = "Protect the images the ECS service runs from ECR lifecycle expiry (#834): a scheduled Lambda tags each pinned image `deployed-<environment>-*`, the ECR lifecycle policy keeps the newest deployed_image_retain_count of those ahead of every other rule, and an alarm fires if a pinned image is missing or unprotected. Has no effect when none of the service's images are in this account's ECR."
  type        = bool
  default     = true
}

variable "deployed_image_retain_count" {
  description = "Deployed images kept per ECR repository by the top-priority lifecycle rule (#834). This is the rollback depth: the last N images that actually ran."
  type        = number
  default     = 5
}

variable "watchdog_metric_namespace" {
  description = "CloudWatch namespace for the hibernate watchdog drift-correction metric. Kept in sync between the Lambda env and its PutMetricData IAM condition (#573)."
  type        = string
  default     = "SPARC/Hibernate"
}

# --- OSCAL export signing (#880) -------------------------------------------
# Turn each on only AFTER its secret holds a valid value
# (docs/dev/export_signing_key.md): ECS cannot start a task whose secret is
# empty, and SPARC refuses every OSCAL export (503) on an unreadable key.
variable "export_signing_enabled" {
  description = "Inject SPARC_EXPORT_SIGNING_KEY into the SPARC task and grant the execution role read on it (#880). Needs SPARC v1.17.12 / v2.0.1+ and a populated secret. Default off: exports stay unsigned."
  type        = bool
  default     = false
}

variable "export_signing_next_enabled" {
  description = "Inject SPARC_EXPORT_SIGNING_KEY_NEXT (the announced next key) during a rotation (#880). Default off."
  type        = bool
  default     = false
}

# --- PIV/CAC mutual TLS (#559) ---------------------------------------------
variable "enable_piv_mtls" {
  description = "Enable SPARC PIV/CAC auth over ALB passthrough mTLS on the single HTTPS listener (#559). Cert-less (OIDC) users unaffected; the PIV cert is forwarded to SPARC as X-Amzn-Mtls-Clientcert. Default off."
  type        = bool
  default     = false
}
variable "sparc_piv_identity_source" {
  description = "How SPARC maps the client cert to a user (email/subject_cn/edipi_cn/upn) (#559)"
  type        = string
  default     = "email"
}
variable "sparc_require_auth_methods" {
  description = "CSV allowlist to require strong auth org-wide (e.g. oidc,piv); empty = not enforced (#805)"
  type        = string
  default     = ""
}
variable "sparc_piv_accepted_issuers" {
  description = "CSV issuer-DN substring filter for accepted PIV certs (#804); empty = accept whatever the gateway forwarded"
  type        = string
  default     = ""
}

# --- ECR ENHANCED scanning (#635) ---
variable "enable_enhanced_scanning" {
  description = "Enable Amazon Inspector ENHANCED ECR registry scanning with CONTINUOUS_SCAN (RA-5). BASIC scan-on-push produces nothing on our OCI image indexes. Account-level singleton; bills per scan and per rescan."
  type        = bool
  default     = false
}

##########################
# AWS Config (#597 — consolidated from the standalone AWS/config root)
##########################

variable "enable_aws_config" {
  description = "Provision AWS Config in THIS state (#597): configuration recorder, recorder status, delivery channel and 9 AWS-managed rules, plus the service role in the IAM module. Consolidated from AWS/config, whose separate remote state cost a full extra CI job per merge (~79s, ~63s of it container and backend overhead) to reconcile resources that change a few times a year. The prod migration is COMPLETE — the 16 resource instances live in this state and prod sets this true; setting it back to false would make every count evaluate to 0, which Terraform reads as a destroy of the account's configuration recorder and its history. Default false so a fresh boundary opts in deliberately: the recorder, recorder status, delivery channel and conformance pack are ACCOUNT-LEVEL SINGLETONS, so in an account that already records they must be imported (scripts/migrate_aws_config_state.sh), not created."
  type        = bool
  default     = false
}

variable "enable_conformance_pack" {
  description = "Provision the NIST 800-53 Rev 5 conformance pack alongside the individual managed rules (#597). Gated separately because the pack carries its own per-rule cost."
  type        = bool
  default     = false
}

variable "config_snapshot_frequency" {
  description = "AWS Config configuration-snapshot delivery frequency (#597). AWS enforces a 24h minimum so this documents intent; rule evaluations are change-triggered, meaning cost tracks deploy frequency rather than this value."
  type        = string
  default     = "TwentyFour_Hours"
}

variable "audit_logs_bucket_name" {
  description = "WORM audit-logs bucket that AWS Config delivers configuration snapshots and history to (#484). Also scoped into the Config service role's inline delivery policy in the IAM module."
  type        = string
  default     = ""
}

# --- s3-write-metrics (#756) -------------------------------------------------

variable "enable_s3_write_metrics" {
  description = "Provision s3-write-metrics: per-key, per-principal S3 write attribution built from CloudTrail data events (Glue partition-projected table -> nightly Athena rollup to Parquet -> static HTML report). Attaches to the EXISTING example trail rather than creating one, because that trail already carries an AWS::S3::Object selector over every bucket — the data events are already being paid for and currently discarded. Default false."
  type        = bool
  default     = false
}

variable "s3_write_metrics_monitored_buckets" {
  description = "Buckets to attribute writes for. Objects are read from the trail's logs, so adding a bucket costs Athena scan rather than new CloudTrail charges. NEVER include the trail's own log bucket: CloudTrail writes its logs with PutObject, so monitoring that bucket makes every delivery generate an event that generates another delivery."
  type = list(object({
    bucket_arn = string
    prefixes   = optional(list(string), [])
  }))
  default = []
}

variable "s3_write_metrics_log_bucket_name" {
  description = "Existing CloudTrail log bucket to read. Ours is the audit bucket, which this module does not own."
  type        = string
  default     = ""
}

variable "s3_write_metrics_log_key_prefix" {
  description = "Key prefix ahead of AWSLogs/ in the log bucket. Ours is 'cloudtrail' — a trail configured with an S3KeyPrefix stores objects under <prefix>/AWSLogs/..., and a path built without it lists empty rather than erroring."
  type        = string
  default     = ""
}

variable "s3_write_metrics_source_log_kms_key_arns" {
  description = "CMKs the CloudTrail objects are encrypted with — the TRAIL's key, not ours. Omitting this leaves s3:GetObject succeeding while the decrypt fails, which surfaces as a confusing AccessDenied from Athena rather than from KMS."
  type        = list(string)
  default     = []
}

variable "s3_write_metrics_source_regions" {
  description = "Regions whose CloudTrail paths are projected. S3 object-level events are logged in the BUCKET's region, so this should list only that — accounts x regions is a cross product of projected partitions, and our multi-region trail writes paths for 17 regions that can never match an S3 data event for a us-east-1 bucket."
  type        = list(string)
  default     = []
}

variable "s3_write_metrics_projection_start_date" {
  description = "First date (yyyy/MM/dd) of projected partitions. Set to the day the module is enabled, not an earlier date: earlier only costs empty-partition probes."
  type        = string
  default     = ""
}

variable "s3_write_metrics_retention_days" {
  description = "Retention for the DERIVED artefacts this module owns — the Parquet rollup, Athena results and rendered reports. The raw CloudTrail JSON is the audit bucket's and stays under its own lifecycle."
  type        = number
  default     = 90
}
