# OSCAL export signing key (#880)

SPARC signs every OSCAL export (SSP, SAP, SAR, POA&M, CDEF, mapping) with a detached
Ed25519 signature ([sparc#1423](https://github.com/risk-sentinel/sparc/issues/1423),
SPARC v1.17.12 / v2.0.1 and later). Consumers verify a document against SPARC's published
public key before trusting it. SPARC Horizon requires a verified signature before it reads
any role content from an SSP.

| Variable | Secret | Terraform switch |
|---|---|---|
| `SPARC_EXPORT_SIGNING_KEY` | `${prefix}/SPARC_EXPORT_SIGNING_KEY` | `export_signing_enabled` |
| `SPARC_EXPORT_SIGNING_KEY_NEXT` | `${prefix}/SPARC_EXPORT_SIGNING_KEY_NEXT` | `export_signing_next_enabled` |

Terraform creates both secrets (KMS-encrypted with the stack's customer-managed key) but
**never their values**: the private key does not enter Terraform state. Each switch adds
its variable to the SPARC container's `secrets[]` and grants the ECS execution role
`secretsmanager:GetSecretValue` on that one secret. Both switches default to `false`.

## What SPARC does with the variable

| `SPARC_EXPORT_SIGNING_KEY` | SPARC's behaviour |
|---|---|
| unset (switch off) | Exports are **unsigned**. `…/export/signature` answers 404; a WARN is logged at boot. |
| a valid Ed25519 private key | Exports are signed. The public key and its id are published at `GET /api/v1/federation/identity`; an INFO line at boot names the key id. |
| set but unreadable, or a public key | **Every OSCAL JSON export is refused (503).** An ERROR is logged at boot. |

Two orderings matter:

1. **Store the value before turning the switch on.** ECS cannot start a task whose
   secret has no value, so enabling against an empty secret stops the SPARC task from
   starting.
2. **Store a valid key.** A wrong value doesn't degrade quietly; it takes every OSCAL
   export down until it is fixed.

## Populate the key

Use the base64 of a 32-byte seed. It is a valid Ed25519 private key and avoids PEM
newlines in the secret value. Run this on an operator workstation with credentials that
can write the secret. The key goes from `openssl` to Secrets Manager through a file in a
private temporary directory and is never printed.

```bash
SECRET_ID="example/SPARC_EXPORT_SIGNING_KEY"   # ${prefix}/SPARC_EXPORT_SIGNING_KEY
umask 077
work="$(mktemp -d)"
openssl rand -base64 32 | tr -d '\n' > "$work/key"

# Refuse anything that is not exactly 32 bytes of base64-encoded seed.
[ "$(base64 -d < "$work/key" | wc -c | tr -d ' ')" = 32 ] || { echo "bad key length" >&2; rm -rf "$work"; exit 1; }

aws secretsmanager put-secret-value \
  --secret-id "$SECRET_ID" \
  --secret-string "file://$work/key" \
  --query VersionId --output text
rm -rf "$work"
```

A PEM private key (`openssl genpkey -algorithm ed25519`) also works: store the whole PEM,
newlines included, with `--secret-string file://…`. Never store a public key in
`SPARC_EXPORT_SIGNING_KEY`.

Confirm the secret now has a current version, without reading the value:

```bash
aws secretsmanager describe-secret --secret-id "$SECRET_ID" \
  --query 'VersionIdsToStages' --output json
```

## Turn signing on

Once the secret holds a valid key **and** SPARC v1.17.12 / v2.0.1 or later is the
deployed (or same-PR) image, set in `AWS/ECS/envs/<env>/terraform.tfvars`:

```hcl
export_signing_enabled = true
```

The plan should show the task definition replaced with a `SPARC_EXPORT_SIGNING_KEY`
entry in the SPARC container's `secrets`, and the execution role's secrets policy gaining
the secret's ARN. Nothing else.

## Verify

After the deploy settles:

- The boot log shows `[SPARC] OSCAL exports are signed (sparc-ed25519-…)`, not the WARN.
- `GET /api/v1/federation/identity` lists exactly one key with `status: "current"`.
- `GET /api/v1/ssp_documents/<id>/export/signature` answers 200.

If exports answer 503 instead, the value is unreadable. Fix the secret value and force a
new deployment, or set `export_signing_enabled = false` and deploy to return to unsigned
exports.

## Rotate

Consumers pin the public key, so a rotation is announced before it takes effect.
Signatures carry no stored state, so a rotation needs no data migration.

1. **Announce the next key.** Generate the new key as above. Store it, or only its public
   PEM, in `${prefix}/SPARC_EXPORT_SIGNING_KEY_NEXT`. Set
   `export_signing_next_enabled = true` and deploy. SPARC lists the key at
   `/api/v1/federation/identity` with `status: "next"`, and consumers add it to their pins.
2. **Promote it, after consumers confirm.** Put the new **private** key into
   `${prefix}/SPARC_EXPORT_SIGNING_KEY`, set `export_signing_next_enabled = false`, and
   deploy. New exports are signed with the new key. Leave the `_NEXT` secret's value in
   place until the next rotation overwrites it; nothing reads it while its switch is off.

## Controls

The compliance mapping is in `AWS/CDEF/ECS/component-definition-secrets.json`: SC-12 (key
establishment and announced rotation), SC-13 (Ed25519 signatures, KMS at rest), SI-7
(integrity of exported information) and AU-10 (non-repudiation). Both secrets are
accepted CKV2_AWS_57 findings in `checkov-baseline.yml`: rotation is the announced
two-step change above, not a Secrets Manager rotation Lambda.
