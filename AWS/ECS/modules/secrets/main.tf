locals {
  name_prefix = "${var.project_name}-${var.environment}"

  oidc_redirect_uri = var.sparc_oidc_redirect_uri != "" ? var.sparc_oidc_redirect_uri : "${var.sparc_app_url}/auth/oidc/callback"

  admin_email = var.admin_email != "" ? var.admin_email : "admin@${var.project_name}.local"
}

# ---------------------------------------------------------------------------
# Auto-generate SECRET_KEY_BASE
# ---------------------------------------------------------------------------

resource "random_password" "secret_key_base" {
  length  = 128
  special = false
}

# ---------------------------------------------------------------------------
# SPARC_HASH — per-instance master secret for SparcKeyDerivation (#195).
# Lives in its own dedicated SM secret so the rotation cadence stays
# independent of SECRET_KEY_BASE / app-secrets and the audit trail is
# attributable. SPARC falls back to SECRET_KEY_BASE with a warning if
# unset; provisioning explicitly keeps the FedRAMP IA-5/SC-12/SC-13
# story clean.
# ---------------------------------------------------------------------------

resource "random_password" "sparc_hash" {
  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "sparc_hash" {
  name        = "${local.name_prefix}/SPARC_HASH"
  description = "Per-instance master secret for SparcKeyDerivation. HKDF input for purpose-specific symmetric keys (federation peer credentials, future per-purpose subsystem keys). See docs/dev/admin_rotation.md for rotation procedure (#195)."
  kms_key_id  = var.kms_key_arn

  tags = {
    Name = "${local.name_prefix}-sparc-hash"
  }
}

resource "aws_secretsmanager_secret_version" "sparc_hash" {
  secret_id = aws_secretsmanager_secret.sparc_hash.id

  # Plain-string secret value (#195). Rotation re-encrypts dependent
  # rows via SPARC's sparc:reencrypt:rotate_master_key rake task —
  # ignore_changes so post-rotation drift doesn't trigger a Terraform
  # rollback to the original value.
  lifecycle {
    ignore_changes = [secret_string]
  }

  secret_string = random_password.sparc_hash.result
}

# ---------------------------------------------------------------------------
# Rotation Lambda service-account token (#197)
#
# Operator-populated post-apply with a sparc_sa_* Bearer token created in
# SPARC's admin UI (or via seed task). The rotation Lambda authenticates
# to POST /api/admin/refresh_credentials with this token rather than SigV4
# per the v2 design refinement on risk-sentinel/sparc#403.
#
# No aws_secretsmanager_secret_version here — value lives outside Terraform
# state. See docs/dev/admin_rotation.md for the population recipe.
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "rotation_lambda_token" {
  name        = "${local.name_prefix}/rotation-lambda-token"
  description = "SPARC service-account Bearer token used by the admin-rotation Lambda to authenticate to POST /api/admin/refresh_credentials. Populated out-of-band per docs/dev/admin_rotation.md (#197)."
  kms_key_id  = var.kms_key_arn

  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-rotation-lambda-token"
  }
}

# ---------------------------------------------------------------------------
# OSCAL export signing keys (#880)
#
# SPARC signs every OSCAL export with a detached Ed25519 signature
# (sparc#1423, v1.17.12 / v2.0.1) using SPARC_EXPORT_SIGNING_KEY, and lists
# SPARC_EXPORT_SIGNING_KEY_NEXT as the announced next key during a rotation.
#
# No aws_secretsmanager_secret_version here: the private key never enters
# Terraform state. Populate out-of-band per docs/dev/export_signing_key.md.
# Both shells always exist so a value can be stored BEFORE the task definition
# references it. ECS cannot start a task whose secret has no value, and SPARC
# refuses every OSCAL export (503) if the value is not a readable Ed25519 key.
# Injection is gated separately by export_signing_enabled /
# export_signing_next_enabled in the root module.
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "export_signing_key" {
  # No auto-rotation: a rotation is a two-step announced change that consumers
  # must pin first (docs/dev/export_signing_key.md), not a Secrets Manager
  # rotation Lambda. Accepted finding tracked in checkov-baseline.yml (CKV2_AWS_57).
  name        = "${local.name_prefix}/SPARC_EXPORT_SIGNING_KEY"
  description = "Ed25519 private key SPARC signs OSCAL exports with (base64 32-byte seed or PEM). Populated out-of-band per docs/dev/export_signing_key.md (#880)."
  kms_key_id  = var.kms_key_arn

  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-export-signing-key"
  }
}

resource "aws_secretsmanager_secret" "export_signing_key_next" {
  # Same posture as export_signing_key above (CKV2_AWS_57 accepted).
  name        = "${local.name_prefix}/SPARC_EXPORT_SIGNING_KEY_NEXT"
  description = "Announced next Ed25519 export-signing key (public PEM is enough), published during a rotation. Populated out-of-band per docs/dev/export_signing_key.md (#880)."
  kms_key_id  = var.kms_key_arn

  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-export-signing-key-next"
  }
}

# ---------------------------------------------------------------------------
# Hibernate-watchdog GitHub App credentials (#573)
#
# JSON {app_id, installation_id, private_key} for the sparc-iac-diagram-bot
# GitHub App. The watchdog Lambda reads this, signs a short-lived RS256 JWT,
# and exchanges it for an installation token to workflow_dispatch the
# hibernate/wake workflow. Gated so the shell only exists when the watchdog is.
#
# No aws_secretsmanager_secret_version here — the private key lives OUTSIDE
# Terraform state. Populate out-of-band per docs/dev/hibernate_watchdog.md.
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "hibernate_watchdog_gh_app" {
  # No auto-rotation: holds an external GitHub App private key rotated at GitHub,
  # not via a Secrets Manager rotation Lambda (same posture as rotation-lambda-
  # token). Accepted finding tracked in checkov-baseline.yml (CKV2_AWS_57).
  count       = var.enable_hibernate_watchdog ? 1 : 0
  name        = "${local.name_prefix}/hibernate-watchdog-gh-app"
  description = "GitHub App credentials {app_id, installation_id, private_key} the hibernate watchdog uses to dispatch the hibernate/wake workflow. Populated out-of-band per docs/dev/hibernate_watchdog.md (#573)."
  kms_key_id  = var.kms_key_arn

  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-hibernate-watchdog-gh-app"
  }
}

# ---------------------------------------------------------------------------
# Application Secrets — all SPARC env vars in one secret
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "app" {
  name       = "${local.name_prefix}/app-secrets"
  kms_key_id = var.kms_key_arn

  tags = {
    Name = "${local.name_prefix}-app-secrets"
  }
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id

  # Match the lifecycle posture of `admin` (#151) and `sparc_hash` (#195):
  # the production value of this secret is fed from CI-only env vars; a
  # local plan without those env vars resolves the inputs to empty strings
  # and proposes a destructive replacement against the CI-applied value.
  # ignore_changes pins terraform to the version it originally wrote and
  # blocks any rotation (out-of-band or local-shell-artifact) from
  # round-tripping through apply. (#241)
  lifecycle {
    ignore_changes = [secret_string]
  }

  secret_string = jsonencode({
    # Only actual credentials — all config moved to ECS environment block.
    # SPARC_HASH lives in its own dedicated secret (#195), not here.
    SECRET_KEY_BASE             = random_password.secret_key_base.result
    SPARC_OIDC_CLIENT_SECRET    = var.sparc_oidc_client_secret
    SPARC_SMTP_PASSWORD         = var.smtp_password
    SPARC_LDAP_BIND_PASSWORD    = var.sparc_ldap_bind_password
    SPARC_GITHUB_CLIENT_SECRET  = var.sparc_github_client_secret
    SPARC_GITLAB_CLIENT_SECRET  = var.sparc_gitlab_client_secret
    SPARC_AWS_LABS_GITHUB_TOKEN = var.sparc_aws_labs_github_token
  })
}

# ---------------------------------------------------------------------------
# Admin Credentials — break-glass + SMTP sender
# ---------------------------------------------------------------------------

resource "random_password" "admin" {
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "admin" {
  name       = "${local.name_prefix}/admin-credentials"
  kms_key_id = var.kms_key_arn

  tags = {
    Name = "${local.name_prefix}-admin-credentials"
  }
}

# aws_secretsmanager_secret_rotation lives in the lambda module to avoid
# a module-level cycle (secrets <-> lambda). See AWS/ECS/modules/lambda/main.tf
# admin-rotation block (#151).

resource "aws_secretsmanager_secret_version" "admin" {
  secret_id = aws_secretsmanager_secret.admin.id

  # `sparc_admin_password` is rotated out-of-band by the admin-rotation
  # Lambda (#151) once enable_admin_rotation is true. After the first
  # successful rotation the AWSCURRENT version diverges from this initial
  # value; ignore_changes prevents Terraform from clobbering it on apply.
  lifecycle {
    ignore_changes = [secret_string]
  }

  secret_string = jsonencode({
    sparc_admin_email    = local.admin_email
    sparc_admin_password = random_password.admin.result
    smtp_username        = var.smtp_username != "" ? var.smtp_username : local.admin_email
    smtp_password        = var.smtp_password
  })
}

# ---------------------------------------------------------------------------
# SMTP credentials — the app's SES SMTP user (#816, conditional)
# ---------------------------------------------------------------------------
# Terraform-owned, unlike app-secrets: the value is derived from the IAM access
# key, never fed by CI, so there is no ignore_changes. A key rotation updates
# this secret in the same apply; running tasks pick it up when they restart.

resource "aws_secretsmanager_secret" "smtp" {
  count       = var.enable_smtp_secret ? 1 : 0
  name        = "${local.name_prefix}/smtp-credentials"
  description = "SES SMTP credential for SPARC's outgoing mail, derived from the app SMTP IAM user (#816). Injected via task-def secrets[]."
  kms_key_id  = var.kms_key_arn

  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-smtp-credentials"
  }
}

resource "aws_secretsmanager_secret_version" "smtp" {
  count     = var.enable_smtp_secret ? 1 : 0
  secret_id = aws_secretsmanager_secret.smtp[0].id

  secret_string = jsonencode({
    SPARC_SMTP_USERNAME = var.smtp_secret_username
    SPARC_SMTP_PASSWORD = var.smtp_secret_password
  })
}

# ---------------------------------------------------------------------------
# Heimdall Secrets — JWT secret + admin credentials (conditional)
# ---------------------------------------------------------------------------

resource "random_password" "heimdall_jwt" {
  count   = var.enable_heimdall ? 1 : 0
  length  = 64
  special = false
}

resource "random_password" "heimdall_admin" {
  count   = var.enable_heimdall ? 1 : 0
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "heimdall" {
  count      = var.enable_heimdall ? 1 : 0
  name       = "${local.name_prefix}/heimdall-credentials"
  kms_key_id = var.kms_key_arn

  tags = {
    Name = "${local.name_prefix}-heimdall-credentials"
  }
}

resource "aws_secretsmanager_secret_version" "heimdall" {
  count     = var.enable_heimdall ? 1 : 0
  secret_id = aws_secretsmanager_secret.heimdall[0].id

  secret_string = jsonencode({
    ADMIN_EMAIL         = var.heimdall_admin_email != "" ? var.heimdall_admin_email : local.admin_email
    ADMIN_PASSWORD      = random_password.heimdall_admin[0].result
    JWT_SECRET          = random_password.heimdall_jwt[0].result
    OIDC_CLIENT_SECRET  = var.heimdall_oidc_client_secret
    GITHUB_CLIENTSECRET = var.heimdall_github_client_secret
  })
}

# Break-glass role moved to modules/iam/secrets.tf per the IAM-locality rule (#238).
