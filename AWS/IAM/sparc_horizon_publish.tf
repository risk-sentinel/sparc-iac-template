# =============================================================================
# sparc-horizon image publisher role (#856): push to ECR `sparc-horizon` only.
#
# sparc-horizon releases its image from its own repository (its
# build-sign-publish.yml), the way sparc does through sparc_app_ci.tf, so the
# container-build-sign publisher can't be reused: that role trusts only
# container-build-sign's own tags.
#
# ---- Trust ------------------------------------------------------------------
#
# The push runs in sparc-horizon's `build-and-push` job, which declares
# `environment: production` (the release approval). A job-level environment
# REPLACES the ref in the OIDC subject, so the claim GitHub sends is
#
#   repo:<org>@<org-id>/sparc-horizon@<repo-id>:environment:production
#
# (immutable form: sparc-horizon was created after GitHub's switch, #719), not
# `...:ref:refs/tags/v*`. A tag-only pattern would never match and every
# release would fail with "Not authorized to perform
# sts:AssumeRoleWithWebIdentity". Both subject forms of the environment are
# trusted, and the tag patterns are kept for a release job without an
# environment.
#
# The environment is what restricts this role to releases, so its settings in
# sparc-horizon are part of this control: a deployment rule limiting
# `production` to `v*` tags, and required reviewers. Without them, any workflow
# on any branch that declares `environment: production` could assume the role.
#
# ---- Permissions ------------------------------------------------------------
#
# ECR push to `sparc-horizon` only. No S3 (evidence stays on the separate
# sparc-horizon-emit role) and no other repository. Dry runs (pull requests,
# dispatches) stop before the approval and never request this role.
# =============================================================================

data "aws_iam_policy_document" "sparc_horizon_publish_trust" {
  count = var.enable_sparc_horizon_publish ? 1 : 0

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github[0].arn]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values = [
        "repo:${var.github_org}/sparc-horizon:environment:production",
        "repo:${var.github_org}@*/sparc-horizon@*:environment:production",
        "repo:${var.github_org}/sparc-horizon:ref:refs/tags/v*",
        "repo:${var.github_org}@*/sparc-horizon@*:ref:refs/tags/v*",
      ]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sparc_horizon_publish" {
  count                = var.enable_sparc_horizon_publish ? 1 : 0
  name                 = "${local.name_prefix}-sparc-horizon-publish"
  assume_role_policy   = data.aws_iam_policy_document.sparc_horizon_publish_trust[0].json
  max_session_duration = 3600

  tags = {
    Name    = "${local.name_prefix}-sparc-horizon-publish"
    Purpose = "sparc-horizon-image-publish"
  }
}

data "aws_iam_policy_document" "sparc_horizon_publish" {
  count = var.enable_sparc_horizon_publish ? 1 : 0

  # The ECR auth token is account-level; the API takes no resource.
  statement {
    sid       = "ECRAuth"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  # The same action set as the container-build-sign publisher, on one repository.
  statement {
    sid       = "ECRPushHorizon"
    actions   = local.cbs_publisher_ecr_push_actions
    resources = ["arn:aws:ecr:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:repository/sparc-horizon"]
  }
}

resource "aws_iam_role_policy" "sparc_horizon_publish" {
  count  = var.enable_sparc_horizon_publish ? 1 : 0
  name   = "ecr-publish"
  role   = aws_iam_role.sparc_horizon_publish[0].id
  policy = data.aws_iam_policy_document.sparc_horizon_publish[0].json
}
