# Terraform outputs in job summaries

Deploy workflows publish the root module's outputs as a table in the GitHub
Actions job summary. Reviewers and operators copy ARNs, hostnames and role names
from it into repository secrets and runbooks. This note covers how to produce that
table safely and how to write outputs that make it useful.

## Always go through the script

```bash
terraform output -json \
  | python3 "$GITHUB_WORKSPACE/scripts/terraform_output_summary.py" --title "Deploy outputs" \
  >> "$GITHUB_STEP_SUMMARY"
```

**Never build the table with an inline `jq` filter.** `terraform output -json`
returns **sensitive values in cleartext**; it only adds `"sensitive": true` next to
them. GitHub does not mask Terraform output values, so a filter that forgets that
flag publishes the secret to everyone who can read the run, for as long as the run
is retained. That is exactly how an SES SMTP password reached every deploy summary
here for eleven weeks (#788).

`scripts/terraform_output_summary.py`:

| Behaviour | Why |
| --- | --- |
| A sensitive output is listed by name, with its value **withheld** | The table still shows the output exists and where to read it (`terraform output -raw <name>` by an operator) |
| Maps and lists are rendered, one entry per line | A `type == "string"` filter silently drops them, including the role-ARN maps teams copy into secrets |
| `--redact-account-ids` replaces 12-digit account ids with `[account]` | For summaries that will be shared beyond the team. Off by default, because ARNs copied into secrets must be exact |
| `\|` and newlines are escaped | A value cannot break the table |
| Exits 1 on input that is not `terraform output -json` | A broken capture is loud instead of an empty table |

`oscal/scripts/tests/test_terraform_output_summary.py` asserts that no sensitive
value of any type reaches the output, and fails if any workflow under `.github/`
pipes `terraform output -json` into `jq`.

## Writing outputs that make the table useful

- **Mark every secret `sensitive = true`.** It is the only signal the script has.
  Anything derived from a secret (an SMTP password from an access key, a
  connection string) is a secret too.
- **Surface what operators need at the root you apply.** The summary shows the
  root module's outputs only. A module output nobody re-exports at the root is
  invisible here. There is no need for a separate aggregation layer: the root
  `outputs.tf` *is* the aggregation.
- **Write each `description` for the person holding the value.** Say what to do
  with it, e.g. "set as the `<REPO>_SCAN_ARN` secret on that repository; read
  with `terraform output -json profile_scan_role_arns`". `terraform output -json`
  does not carry descriptions, so the description lives in `outputs.tf`, and the
  table's output name should lead there.
- **Prefer a map over N near-identical outputs** for per-repository or
  per-environment values. One map output renders as one readable row.
- **Return `null` for disabled features**, not an empty string, so the row reads
  `—` and a missing value is unambiguous.
