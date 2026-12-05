# =============================================================================
# SES SMTP send-as user (#528 Phase 3)
#
# SES SMTP requires long-lived IAM-user credentials (there is no OIDC/role path
# for SMTP). The v4-derived SMTP password is surfaced (sensitive) for one-time
# mail-client configuration (iCloud / ATT). Scope: ses:SendRawEmail only.
# =============================================================================

resource "aws_iam_user" "ses_smtp" {
  count = var.enable_ses_smtp ? 1 : 0
  name  = "${local.name_prefix}-ses-smtp"
  tags  = { Name = "${local.name_prefix}-ses-smtp" }
}

# Rotation handle (#792). The access key has no input that can change, so
# nothing in config could ever replace it. This holds the operator-set
# ses_smtp_key_generation; changing that value replaces the key below.
# Only a CHANGE to this resource triggers the replacement: the apply that first
# creates it leaves the existing key alone.
resource "terraform_data" "ses_smtp_key_generation" {
  count = var.enable_ses_smtp ? 1 : 0
  input = var.ses_smtp_key_generation
}

resource "aws_iam_access_key" "ses_smtp" {
  count = var.enable_ses_smtp ? 1 : 0
  user  = aws_iam_user.ses_smtp[0].name

  # Rotate by changing ses_smtp_key_generation (#792). The new key is created
  # before the old one is deleted (an IAM user may hold two), but both happen in
  # one apply: the old SMTP password stops working when that apply finishes, and
  # the new one must then be read (terraform output -raw ses_smtp_password) and
  # entered in the mail clients.
  lifecycle {
    replace_triggered_by  = [terraform_data.ses_smtp_key_generation[count.index]]
    create_before_destroy = true
  }
}

data "aws_iam_policy_document" "ses_smtp" {
  count = var.enable_ses_smtp ? 1 : 0
  statement {
    sid       = "SESSendAs"
    actions   = ["ses:SendRawEmail"]
    resources = ["*"]

    # Send-as is limited to the mailboxes this credential exists for (#790): the
    # addresses SES receives and forwards (ses_recipients, passed in by the root).
    # Without it the password could send as any address on every verified
    # identity. Derived, not a second list, so adding a recipient is enough.
    # aws:SourceIp is deliberately absent: the clients are personal mail apps on
    # changing networks. An empty list leaves the statement unconditioned.
    dynamic "condition" {
      for_each = length(var.ses_send_as_addresses) > 0 ? [1] : []
      content {
        test     = "StringEquals"
        variable = "ses:FromAddress"
        values   = var.ses_send_as_addresses
      }
    }
  }
}

resource "aws_iam_user_policy" "ses_smtp" {
  count  = var.enable_ses_smtp ? 1 : 0
  name   = "ses-smtp-send"
  user   = aws_iam_user.ses_smtp[0].name
  policy = data.aws_iam_policy_document.ses_smtp[0].json
}

# =============================================================================
# SES SMTP user for the SPARC app's outgoing mail (#816)
#
# Separate from the send-as user above, which serves personal mail clients, so
# rotating one never breaks the other. It may send only as the app's From
# address. The credential goes straight into a Terraform-owned Secrets Manager
# secret (secrets module, smtp-credentials) that the task definition reads, so
# no operator ever handles the password and a rotation reaches the app on its
# next task start.
# =============================================================================

resource "aws_iam_user" "ses_app_smtp" {
  count = var.enable_ses_app_smtp ? 1 : 0
  name  = "${local.name_prefix}-ses-app-smtp"
  tags  = { Name = "${local.name_prefix}-ses-app-smtp" }

  lifecycle {
    precondition {
      condition     = var.ses_app_from_address != ""
      error_message = "enable_ses_app_smtp needs a From address (ses_from_address in the root module)."
    }
  }
}

# Rotation handle, as for the send-as key (#792).
resource "terraform_data" "ses_app_smtp_key_generation" {
  count = var.enable_ses_app_smtp ? 1 : 0
  input = var.ses_app_smtp_key_generation
}

resource "aws_iam_access_key" "ses_app_smtp" {
  count = var.enable_ses_app_smtp ? 1 : 0
  user  = aws_iam_user.ses_app_smtp[0].name

  # Changing ses_app_smtp_key_generation replaces the key in one apply. The
  # smtp-credentials secret updates in the same apply; running tasks keep the
  # old password until they restart, so rotate together with a deployment.
  lifecycle {
    replace_triggered_by  = [terraform_data.ses_app_smtp_key_generation[count.index]]
    create_before_destroy = true
  }
}

data "aws_iam_policy_document" "ses_app_smtp" {
  count = var.enable_ses_app_smtp ? 1 : 0
  statement {
    sid       = "SESSendAsApp"
    actions   = ["ses:SendRawEmail"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = [var.ses_app_from_address]
    }
  }
}

resource "aws_iam_user_policy" "ses_app_smtp" {
  count  = var.enable_ses_app_smtp ? 1 : 0
  name   = "ses-app-smtp-send"
  user   = aws_iam_user.ses_app_smtp[0].name
  policy = data.aws_iam_policy_document.ses_app_smtp[0].json
}
