# Rotating the SES SMTP credential

The SES SMTP send-as credential (#528 Phase 3) is an IAM access key on the
`<name_prefix>-ses-smtp` user. SES SMTP has no role or OIDC path, so the key is
long-lived and has to be rotated deliberately: on a schedule, and immediately
after any suspected exposure.

Rotation is one reviewed line in the environment tfvars (#792).

## How it works

`ses_smtp_key_generation` is the date the current key was issued. It feeds
`terraform_data.ses_smtp_key_generation` in `AWS/IAM/ses_smtp.tf`, and the access
key carries:

```hcl
lifecycle {
  replace_triggered_by  = [terraform_data.ses_smtp_key_generation[count.index]]
  create_before_destroy = true
}
```

Changing the date updates the `terraform_data` resource, which replaces the key.
The new key is created first, then the old one is deleted, in the same apply.

**Only a change triggers the replacement.** The apply that first *creates* the
`terraform_data` resource does not touch an existing key. An environment adopting
this therefore sets the value to the date its current key was issued, deploys
once (no key change), and rotates with a second change.

## Procedure

1. In `AWS/ECS/envs/<env>/terraform.tfvars`, set `ses_smtp_key_generation` to
   today's date (`YYYY-MM-DD`). Open a PR.
2. Check the plan on the PR. Expect exactly:
   - `terraform_data.ses_smtp_key_generation[0]` updated in place
   - `aws_iam_access_key.ses_smtp[0]` replaced, "due to changes in
     replace_triggered_by", create before destroy
3. Merge. **The old SMTP password stops working when the deploy applies.**
   Send-as from mail clients fails from that point until step 5. Inbound
   forwarding is unaffected: it uses the forwarder Lambda's role.
4. Confirm the deploy summary lists `ses_smtp_password` as withheld. CI never
   prints it (#788).
5. From a workstation with access to the state, read the new credential and enter
   it in each mail client:

   ```bash
   cd AWS/ECS
   terraform output -raw ses_smtp_username
   terraform output -raw ses_smtp_password
   ```

   Do not use `terraform output -json`, which returns every sensitive value in
   cleartext. Do not paste the password into an issue, PR or chat.
6. Send a test message as one of the `ses_recipients` addresses.
7. Confirm the user has a single access key and that its creation date is the
   deploy's:

   ```bash
   aws iam list-access-keys --user-name <name_prefix>-ses-smtp
   ```

## Notes

- The SMTP username is the access key id, so it changes on every rotation too.
- An IAM user can hold two access keys. If a second key was created out of band,
  the create-before-destroy step fails with `LimitExceeded`; delete the stray key
  and re-run the deploy.
- The key is granted `ses:SendRawEmail` only, and only as the `ses_recipients`
  addresses (#790).

## The application's SMTP credential (#816)

SPARC's own outgoing mail uses a second, separate IAM user,
`<name_prefix>-ses-app-smtp`. It may send only as `ses_from_address`. No one
reads its password: Terraform writes the username and password to the
`<name_prefix>/smtp-credentials` secret, and the task definition injects
`SPARC_SMTP_USERNAME` and `SPARC_SMTP_PASSWORD` from it.

To rotate it:

1. Change `ses_app_smtp_key_generation` in the environment tfvars to today's
   date, and merge. The deploy replaces the key and updates `smtp-credentials`
   in the same apply.
2. Running tasks still hold the old password, which the apply deleted, so
   outgoing mail fails until they restart. Restart them in the same session:

   ```bash
   aws ecs update-service --cluster <name_prefix> --service <name_prefix> --force-new-deployment
   ```

   The nightly wake also restarts them, but mail fails until then.
3. Send one test mail from SPARC (for example, a password reset to a test user)
   and confirm it arrives.

Rotating one user never affects the other: the mail-client credential above
and the application credential are independent.
