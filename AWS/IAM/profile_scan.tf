# =============================================================================
# Profile scan roles (#767): one READ-ONLY identity per aws:// profile repository.
#
# Each profile repository's `self-test` workflow executes its own profile against
# the account. It was wired to AWS_CI_EXECUTE_ROLE_ARN, the ci-execute DEPLOY role,
# which is role-chained from ci-trust and never assumable by OIDC directly, so no
# self-test could authenticate. A compliance scan also has no business holding
# deploy permissions.
#
# Same shape as the emit roles (profile_emit.tf), for the same reasons: one role per
# repository gives CloudTrail attribution and independent revocation, and a
# compromised token in one repository scans as that repository only. for_each over
# one definition keeps the nine structurally identical.
#
# Permissions match sparc-validate-scanner: SecurityAudit + ViewOnlyAccess + the
# shared InSpec extras document (main.tf). Read-only, no evidence write; the emit
# role remains the only path to the bucket.
#
# Trust pins the IMMUTABLE claims (repository_owner_id, repository_id), so renamed
# repositories that present `repo:<org>@<id>/<repo>@<id>:…` still match (#662). The
# repository ids come from var.profile_emit_repos, so a repository is onboarded
# once; a precondition on the role rejects a name that is not there.
#
# Hand each ARN to its repository as a `<REPO>_SCAN_ARN` org secret scoped to that
# one repository, as with <REPO>_EMIT_ARN.
# =============================================================================

locals {
  profile_scan_roles = var.enable_profile_scan ? { for r in var.profile_scan_repos : r => lookup(var.profile_emit_repos, r, "") } : {}
}

data "aws_iam_policy_document" "profile_scan_trust" {
  for_each = local.profile_scan_roles

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github[0].arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_owner_id"
      values   = [var.github_owner_id]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_id"
      values   = [each.value]
    }

    # Defence in depth and a reviewable ref axis; the wildcards accept both the
    # classic and the immutable subject form, as in profile_emit.tf.
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_org}*/${each.key}*:*"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "profile_scan" {
  for_each = local.profile_scan_roles

  # Must stay under `sparc-`: ci-execute's TerraformApplyIAM grant is scoped to
  # role/sparc-*, and a differently-named role fails only at apply.
  name                 = "${local.name_prefix}-${each.key}-scan"
  assume_role_policy   = data.aws_iam_policy_document.profile_scan_trust[each.key].json
  max_session_duration = 3600

  lifecycle {
    # Cross-variable validation needs Terraform 1.9; the root allows >= 1.5.
    precondition {
      condition     = each.value != ""
      error_message = "profile_scan_repos entry \"${each.key}\" is not in profile_emit_repos, so it has no repository id to pin trust to. Add it there first."
    }
  }

  tags = {
    Name       = "${local.name_prefix}-${each.key}-scan"
    Purpose    = "profile-compliance-scan"
    Repository = each.key
  }
}

resource "aws_iam_role_policy_attachment" "profile_scan_security_audit" {
  for_each   = local.profile_scan_roles
  role       = aws_iam_role.profile_scan[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/SecurityAudit"
}

resource "aws_iam_role_policy_attachment" "profile_scan_view_only" {
  for_each   = local.profile_scan_roles
  role       = aws_iam_role.profile_scan[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"
}

resource "aws_iam_role_policy" "profile_scan_inspec" {
  for_each = local.profile_scan_roles
  name     = "inspec-extras"
  role     = aws_iam_role.profile_scan[each.key].id
  policy   = data.aws_iam_policy_document.inspec_scan_extras.json
}
