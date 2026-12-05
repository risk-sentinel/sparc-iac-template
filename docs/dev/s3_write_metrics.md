# s3-write-metrics

> **Layout note.** Upstream (`sparc-validate/s3-write-metrics`) ships this as one
> self-contained module. Here it is decomposed across the per-service modules,
> because this estate is laid out as `AWS/ECS/modules/{aws service}` with an
> `enable_*` variable selecting what gets built:
>
> | piece | module |
> | --- | --- |
> | catalog: raw + rollup tables | `modules/glue` |
> | workgroup, saved queries, `.sql` | `modules/athena` |
> | derived data bucket | `modules/s3` |
> | rollup/report function + schedules | `modules/lambda` |
> | rollup-failure alarm | `modules/cloudwatch` |
> | execution role | `AWS/IAM` (#238) |
>
> All six are gated on `enable_s3_write_metrics`. The trail-creation path is not
> carried at all: `example-trail` already has an `AWS::S3::Object` selector
> over every bucket, this cannot modify a trail it does not own, and a second
> trail would duplicate and re-bill the same data events.
>
> Sections below describing `create_trail`, the log bucket, or module inputs
> refer to upstream and are kept for the design rationale.


Per-key, per-principal write attribution for S3 buckets, as a self-contained
Terraform module. No servers, no scaling group, no dashboard tier to patch.

Answers, for any bucket you point it at:

- Which object keys and prefixes are written to the most
- Which IAM principal (role or user) did each write, from which source IP and user agent
- Which writes were denied, and by whom
- Which principals started writing to a bucket that never wrote to it before
- Which keys are being overwritten in a loop

---

## How it works

```
  monitored S3 buckets
          │  object-level writes (PutObject, DeleteObject, CompleteMultipartUpload, …)
          ▼
  CloudTrail data events              advanced event selectors: writes only,
          │                            scoped to your buckets/prefixes
          ▼
  s3://<log bucket>/AWSLogs/…/CloudTrail/<region>/yyyy/MM/dd/*.json.gz
          │
          │  Glue table with PARTITION PROJECTION  (no crawler, no MSCK REPAIR)
          ▼
  athena: <db>.cloudtrail_s3_data_events        ← raw, for forensics
          │
          │  nightly Lambda: INSERT INTO … GROUP BY  (idempotent per day)
          ▼
  athena: <db>.daily_object_writes  (Parquet)   ← the "lightweight db"
          │                                        1 row per bucket/key/principal/op/day
          ├─► 8 saved Athena queries (console-runnable)
          └─► daily Lambda renders a static HTML report to S3
```

The rollup table *is* the lightweight database. It is Parquet in S3 with a Glue
schema, so it is queryable from Athena, DuckDB, Spark, pandas, or anything else
that reads Parquet — without running a database.

---

## The design decisions, and why

**CloudTrail data events, not S3 server access logs.** Server access logs are
free, but delivery is best-effort with hours of lag, duplicates happen, and the
requester field is a canonical user ID you then have to resolve. CloudTrail gives
you the full `userIdentity` block — role ARN, session name, access key id, MFA
flag, VPC endpoint — at the cost of **$0.10 per 100,000 data events delivered**.
That is the right trade when the output is evidence, not just a graph.

**Writes only, by default.** `readOnly = false` in the event selector. Read
events on a busy bucket outnumber writes by orders of magnitude and you pay per
event. Flip `capture_read_events` only when you specifically need read
attribution, and narrow the prefixes when you do.

**Partition projection on the raw table.** No Glue crawler, no `MSCK REPAIR
TABLE`, no partition-registration Lambda — Athena derives the S3 path from your
`WHERE` clause. The tax is that every query on the raw table *must* filter on
`ts`, or Athena probes every projected partition. The workgroup's scan cutoff
catches that mistake before it becomes a bill.

**The rollup is NOT partition-projected.** Athena's `INSERT INTO` registers new
`dt=` partitions in Glue on write, which is exactly the behavior we want; adding
projection on top of an actively-written table buys nothing and invites a
read/write mismatch. Deliberate asymmetry, not an oversight.

**Idempotent rebuilds.** The Lambda deletes a day's Parquet from S3 before
re-inserting it, and re-runs the trailing `rollup_lookback_days` (default 2)
every night. CloudTrail delivery lags by up to ~15 minutes and straddles the UTC
midnight boundary, so a single-pass "yesterday only" job silently loses events.

**Two identities per row.** `principal_arn` is the role or user
(`sessionContext.sessionIssuer.arn`) — the durable thing you report on, so a
fleet of instances sharing an instance profile collapses to one row.
`actor_arn` is the session, including the role session name — the thing you
investigate with.

**No ASG.** The reporting tier is a Lambda that writes a static HTML file to S3.
If you later want a real BI tool, point QuickSight, Grafana, or a local DuckDB at
the same Parquet — nothing in this module has to change.

---

## Usage

```hcl
module "s3_write_metrics" {
  source = "./s3-write-metrics"

  name_prefix = "datalake-writes"

  monitored_buckets = [
    { bucket_arn = "arn:aws:s3:::my-ingest-bucket" },
    {
      bucket_arn = "arn:aws:s3:::my-shared-bucket"
      prefixes   = ["tenant-a/", "tenant-b/"]
    },
  ]

  projection_start_date = "2026/09/01"  # the day you turn this on
  key_prefix_depth      = 2
  report_window_days    = 14
}
```

Attaching to an existing Organization trail instead of creating one:

```hcl
create_trail             = false
existing_log_bucket_name = "org-log-archive-123456789012"
organization_id          = "o-abc123def4"
source_account_ids       = ["111111111111", "222222222222"]
source_regions           = ["us-gov-west-1"]
```

That path creates no trail, no log bucket, and no bucket policy — only the Glue
tables, workgroup, rollup function, and report. It requires that the existing
trail already has an S3 object-level data event selector covering your buckets;
this module cannot add a selector to a trail it does not own.

See `examples/` for both.

### First run

```bash
terraform apply

# Wait ~15 min for the first CloudTrail delivery, then build the first day:
aws lambda invoke --function-name <lambda_function_name> \
  --cli-binary-format raw-in-base64-out \
  --payload '{"mode":"rollup","dates":["2026-09-16"]}' /dev/stdout

# Render the report on demand:
aws lambda invoke --function-name <lambda_function_name> \
  --cli-binary-format raw-in-base64-out \
  --payload '{"mode":"report"}' /dev/stdout

aws s3 cp s3://<data_bucket_name>/reports/index.html - > report.html && open report.html
```

`terraform output backfill_command` prints a loop that backfills 30 days.

Two operational facts that matter after an outage (#760, #776):

- **The nightly rollup reaches back `LOOKBACK_DAYS` (2) days only.** Any gap longer than
  that is never refilled on its own. Backfill it with explicit `dates`; each day's
  partition is cleared before it is rebuilt, so a re-run is safe.
- **The report's query list is `REPORT_QUERIES`**, wired from the athena module's
  `report_queries` output. Report mode with no queries now **fails** instead of writing a
  header-only page, which looked exactly like a quiet day for the first week in prod.

---

## Cost

The only variable you control that matters much is event volume.

| Component | Rate | 1M writes/month |
|---|---|---|
| CloudTrail data events | $0.10 per 100k delivered | $1.00 |
| S3 storage, raw JSON.gz | ~$0.023/GB-mo | pennies |
| Athena, nightly rollup | $5/TB scanned | cents (one day's partition per run) |
| Athena, report queries | $5/TB scanned | cents (Parquet rollup, not raw) |
| Lambda, 2 invocations/day | — | free tier |

At 100M writes/month the CloudTrail line is $100/month and everything else is
still noise. Three levers, in order of effect: narrow `prefixes`, keep
`capture_read_events = false`, and shorten `raw_log_retention_days` (the rollup,
not the raw JSON, is what you keep long-term).

---

## Gotchas worth knowing before you apply

- **Never point the trail at a monitored bucket.** CloudTrail writes its logs
  with `PutObject`; if that destination is monitored, every delivery generates an
  event that generates another delivery. The module has a `precondition` that
  fails the plan, but if you wire an *existing* trail's bucket into
  `monitored_buckets` yourself, nothing can save you.
- **`ts` is `yyyy/MM/dd` with slashes**, matching the CloudTrail S3 path. `dt` on
  the rollup is `yyyy-MM-dd`. They are different columns on different tables.
- **`source_account_ids` × `source_regions` is a cross product** of projected
  partitions. Listing 12 accounts × 17 regions makes every unfiltered query probe
  204 paths per day. Keep both lists to what actually exists.
- **`projection_start_date` should be the day you enable logging**, not your
  organization's founding. Earlier dates only cost empty-partition probes.
- **Multipart uploads** show up as `CompleteMultipartUpload`, not `PutObject`,
  and `bytesTransferredIn` is frequently absent. Trust `writes`; treat
  `bytes_in` as a lower bound.
- **`rollup_min_writes > 1` permanently drops rows.** Every downstream total
  undercounts by what you dropped. Leave it at 1 unless the rollup is a
  scorecard rather than evidence.
- **KMS on CloudWatch Logs is a separate variable** (`cloudwatch_logs_kms_key_arn`)
  because the key policy must grant `logs.<region>.amazonaws.com`. Reusing the S3
  key without that grant fails the apply.
- **On the `create_trail = false` path, set `source_log_kms_key_arns`.** The
  existing trail's objects are encrypted with *its* CMK, not yours.
  `s3:GetObject` will succeed and the decrypt will still fail, which surfaces as
  a confusing AccessDenied from Athena rather than from KMS.

---

## Editing the queries

Every query is rendered to `s3://<data_bucket>/sql/<name>.sql` at apply time, and
the Lambda reads them from there at runtime. Edit an object in place to change
the next report without a Terraform run; the next `apply` restores the version in
source control. The same SQL is also registered as Athena saved queries, so the
console is usable by someone who has never seen this repo.

| Query | What it answers |
|---|---|
| `daily_volume` | Write volume per bucket per day — the trend line |
| `top_prefixes_by_writes` | Hottest prefixes (use this first on high-cardinality buckets) |
| `top_keys_by_writes` | Hottest individual keys, with the principals behind them |
| `writes_by_principal` | Who writes, how much, to how many keys |
| `principal_prefix_matrix` | Which principal touches which prefix — the "from where" view |
| `overwrite_churn` | Keys rewritten repeatedly: retry storms, missing idempotency |
| `failed_writes` | AccessDenied and other failures, by principal and prefix |
| `new_writers` | Principals writing to a bucket for the first time in 90 days |
| `forensic_drilldown` | Raw events with request ids — edit the placeholders first |

---

## Compliance notes

The controls this gives you direct evidence for, if you are mapping it:

- **AU-2 / AU-3 / AU-12** — object-level audit records with identity, source,
  outcome, and timestamp
- **AU-6** — the daily report and the `new_writers` / `failed_writes` queries are
  the review mechanism
- **AU-9** — log file validation is on; the log bucket denies non-TLS access,
  blocks public access, and is versioned
- **AU-11** — `raw_log_retention_days` for raw records, `rollup_retention_days`
  for the derived record
- **SI-4** — `new_writers` is a baseline-deviation detector you can explain to an
  assessor in one sentence, with no model to defend

`new_writers` is deliberately a plain SQL anti-join rather than anomaly
detection. It produces false positives after a legitimate deploy, and that is the
trade: an assessor can read the query and agree with it.

---

## Module reference

| Output | |
|---|---|
| `rollup_table` | `<db>.daily_object_writes` — query this |
| `raw_table` | `<db>.cloudtrail_s3_data_events` — always filter on `ts` |
| `athena_workgroup` | Run everything here; it pins results location and scan cutoff |
| `data_bucket_name` | Parquet rollup, Athena results, reports, editable SQL |
| `report_url` | `s3://…/reports/index.html` |
| `lambda_function_name` | Invoke with `{"mode":"rollup","dates":["YYYY-MM-DD"]}` to backfill |
| `backfill_command` | Copy-paste 30-day backfill loop |

Requires Terraform >= 1.5 and the AWS provider >= 6.0.

## References

- [CloudTrail pricing](https://aws.amazon.com/cloudtrail/pricing/)
- [Filtering data events with advanced event selectors](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/filtering-data-events.html)
- [Athena: CloudTrail table with partition projection](https://docs.aws.amazon.com/athena/latest/ug/create-cloudtrail-table-partition-projection.html)
- [Athena partition projection](https://docs.aws.amazon.com/athena/latest/ug/partition-projection.html)
