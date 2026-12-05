"""
S3 write-attribution: rollup + report.

Two modes, one function, no third-party dependencies (boto3 only).

  mode="rollup"  Rebuild the last N days of the Parquet rollup from raw
                 CloudTrail data events. Each day is deleted from S3 before it
                 is re-inserted, so the run is idempotent and late-arriving
                 CloudTrail deliveries are picked up on the next pass.

  mode="report"  Run the saved report queries and render a single static HTML
                 page to S3. No server, no dashboard tier to patch.

SQL is read from S3 at runtime (SQL_BUCKET/SQL_PREFIX) so a query can be tuned
without redeploying the function. Terraform re-renders those objects on apply.
"""

import datetime as dt
import html
import json
import logging
import os
import string
import time

import boto3
from botocore.config import Config

LOG = logging.getLogger()
LOG.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

_CFG = Config(retries={"max_attempts": 10, "mode": "adaptive"})
athena = boto3.client("athena", config=_CFG)
s3 = boto3.client("s3", config=_CFG)

DATABASE = os.environ["ATHENA_DATABASE"]
WORKGROUP = os.environ["ATHENA_WORKGROUP"]
SQL_BUCKET = os.environ["SQL_BUCKET"]
SQL_PREFIX = os.environ.get("SQL_PREFIX", "sql/").strip("/") + "/"
ROLLUP_BUCKET = os.environ["ROLLUP_BUCKET"]
ROLLUP_PREFIX = os.environ["ROLLUP_PREFIX"].strip("/") + "/"
REPORT_BUCKET = os.environ["REPORT_BUCKET"]
REPORT_PREFIX = os.environ.get("REPORT_PREFIX", "reports/").strip("/") + "/"
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "2"))
REPORT_QUERIES = [q for q in os.environ.get("REPORT_QUERIES", "").split(",") if q]
REPORT_WINDOW_DAYS = int(os.environ.get("REPORT_WINDOW_DAYS", "14"))

# Bucket names are a global namespace. If one of ours were deleted, another
# account could claim the name and this function would read or write to a
# stranger's bucket without erroring. ExpectedBucketOwner makes S3 refuse the
# call instead, so it fails loudly rather than silently talking to the wrong
# bucket. Required on every call; there is no account-wide setting for it.
BUCKET_OWNER = os.environ["BUCKET_OWNER"]
DEFAULT_MODE = os.environ.get("DEFAULT_MODE", "rollup")

POLL_SECONDS = 2
SAFETY_MARGIN_MS = 20_000


# ---------------------------------------------------------------------------
# Athena
# ---------------------------------------------------------------------------


def read_sql(name):
    key = f"{SQL_PREFIX}{name}.sql"
    body = s3.get_object(Bucket=SQL_BUCKET, Key=key, ExpectedBucketOwner=BUCKET_OWNER)["Body"].read()
    return body.decode("utf-8")


def run_query(sql, context=None, label=""):
    """Start a query and block until it finishes. Returns the execution id."""
    qid = athena.start_query_execution(
        QueryString=sql,
        WorkGroup=WORKGROUP,
        QueryExecutionContext={"Database": DATABASE},
    )["QueryExecutionId"]
    LOG.info("started %s query %s", label or "athena", qid)

    while True:
        if context is not None and context.get_remaining_time_in_millis() < SAFETY_MARGIN_MS:
            athena.stop_query_execution(QueryExecutionId=qid)
            raise TimeoutError(
                f"Lambda ran out of time waiting on {label or qid}; "
                "raise lambda_timeout_seconds or lower rollup_lookback_days."
            )

        ex = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        state = ex["Status"]["State"]
        if state in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(POLL_SECONDS)

    if state != "SUCCEEDED":
        reason = ex["Status"].get("StateChangeReason", "no reason given")
        raise RuntimeError(f"{label or qid} {state}: {reason}")

    scanned = ex.get("Statistics", {}).get("DataScannedInBytes", 0)
    LOG.info("%s succeeded, scanned %s bytes", label or qid, scanned)
    return qid


def fetch_results(qid, max_rows=1000):
    """Return (columns, rows) for a completed query. Row 0 is the header."""
    columns, rows = [], []
    token = None
    while True:
        kwargs = {"QueryExecutionId": qid, "MaxResults": 1000}
        if token:
            kwargs["NextToken"] = token
        page = athena.get_query_results(**kwargs)

        if not columns:
            columns = [
                c["Name"]
                for c in page["ResultSet"]["ResultSetMetadata"]["ColumnInfo"]
            ]
            data_rows = page["ResultSet"]["Rows"][1:]  # strip header row
        else:
            data_rows = page["ResultSet"]["Rows"]

        for r in data_rows:
            rows.append([f.get("VarCharValue") for f in r["Data"]])
            if len(rows) >= max_rows:
                return columns, rows

        token = page.get("NextToken")
        if not token:
            return columns, rows


# ---------------------------------------------------------------------------
# Rollup
# ---------------------------------------------------------------------------


def clear_partition(day):
    """Delete the Parquet for one rollup day so the rebuild is idempotent."""
    prefix = f"{ROLLUP_PREFIX}dt={day.isoformat()}/"
    deleted = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(
        Bucket=ROLLUP_BUCKET, Prefix=prefix, ExpectedBucketOwner=BUCKET_OWNER
    ):
        batch = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if not batch:
            continue
        s3.delete_objects(
            Bucket=ROLLUP_BUCKET,
            Delete={"Objects": batch},
            ExpectedBucketOwner=BUCKET_OWNER,
        )
        deleted += len(batch)
    LOG.info("cleared %s objects under s3://%s/%s", deleted, ROLLUP_BUCKET, prefix)
    return deleted


def do_rollup(event, context):
    template = read_sql("rollup_insert")

    explicit = event.get("dates")
    if explicit:
        days = [dt.date.fromisoformat(d) for d in explicit]
    else:
        lookback = int(event.get("lookback_days", LOOKBACK_DAYS))
        today = dt.datetime.now(dt.timezone.utc).date()
        days = [today - dt.timedelta(days=n) for n in range(1, lookback + 1)]

    results = []
    for day in sorted(days):
        clear_partition(day)
        sql = template.replace("@@TS_PATH@@", day.strftime("%Y/%m/%d")).replace(
            "@@DT@@", day.isoformat()
        )
        qid = run_query(sql, context=context, label=f"rollup {day.isoformat()}")
        results.append({"date": day.isoformat(), "query_execution_id": qid})

    return {"mode": "rollup", "days": results}


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

_TITLES = {
    "daily_volume": "Daily write volume",
    "top_prefixes_by_writes": "Top prefixes by writes",
    "top_keys_by_writes": "Top object keys by writes",
    "writes_by_principal": "Writes by principal",
    "principal_prefix_matrix": "Principal to prefix matrix",
    "overwrite_churn": "Overwrite churn",
    "failed_writes": "Failed and denied writes",
    "new_writers": "New writers (not seen in prior 90 days)",
}

_NUMERIC_HINTS = (
    "writes",
    "bytes",
    "keys",
    "days",
    "principals",
    "ips",
    "attempts",
)


def _is_numeric_col(name):
    return any(h in name for h in _NUMERIC_HINTS)


def _fmt(value, column):
    if value is None:
        return ""
    if _is_numeric_col(column):
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            try:
                return f"{float(value):,.1f}"
            except (TypeError, ValueError):
                return value
    return value


def render_table(name, columns, rows):
    title = _TITLES.get(name, name.replace("_", " ").capitalize())
    if not rows:
        return (
            f'<section id="{html.escape(name)}"><h2>{html.escape(title)}</h2>'
            "<p class=empty>No rows in this window.</p></section>"
        )

    head = "".join(
        f'<th class="{"num" if _is_numeric_col(c) else ""}">{html.escape(c)}</th>'
        for c in columns
    )
    body = []
    for r in rows:
        cells = "".join(
            f'<td class="{"num" if _is_numeric_col(c) else ""}">'
            f"{html.escape(str(_fmt(v, c)))}</td>"
            for c, v in zip(columns, r)
        )
        body.append(f"<tr>{cells}</tr>")

    return (
        f'<section id="{html.escape(name)}">'
        f"<h2>{html.escape(title)}</h2>"
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div>'
        f'<p class="rowcount">{len(rows)} row{"s" if len(rows) != 1 else ""}</p>'
        "</section>"
    )


def render_trend(columns, rows):
    """Text-labelled bar rows for daily volume. No chart library, no images."""
    try:
        i_dt = columns.index("dt")
        i_w = columns.index("writes")
        i_b = columns.index("bucket_name")
    except ValueError:
        return ""

    totals = {}
    for r in rows:
        try:
            totals[r[i_dt]] = totals.get(r[i_dt], 0) + int(r[i_w] or 0)
        except (TypeError, ValueError):
            continue
    if not totals:
        return ""

    buckets = sorted({r[i_b] for r in rows if r[i_b]})
    peak = max(totals.values()) or 1
    bars = []
    for day in sorted(totals):
        pct = 100.0 * totals[day] / peak
        bars.append(
            f'<div class="bar-row"><span class="bar-label">{html.escape(day)}</span>'
            f'<span class="bar-track"><span class="bar-fill" style="width:{pct:.1f}%"></span></span>'
            f'<span class="bar-value">{totals[day]:,}</span></div>'
        )
    return (
        '<section id="trend"><h2>Writes per day</h2>'
        f'<p class="sub">{len(buckets)} bucket{"s" if len(buckets) != 1 else ""}: '
        f'{html.escape(", ".join(buckets))}</p>'
        f'<div class="bars">{"".join(bars)}</div></section>'
    )


_PAGE = string.Template(
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>S3 write attribution</title>
<style>
  :root {
    --bg: #ffffff; --panel: #f7f7f8; --border: #e3e3e6;
    --text: #1b1b1f; --muted: #6b6b76; --accent: #2f6f4e; --accent-soft: #dfeee6;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16161a; --panel: #1e1e23; --border: #32323a;
      --text: #e9e9ec; --muted: #9a9aa6; --accent: #6fbf94; --accent-soft: #24382e;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 32px 16px 64px; background: var(--bg); color: var(--text);
    font: 15px/1.5 ui-sans-serif, -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  .wrap { max-width: 1100px; margin: 0 auto; }
  header { border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 8px; }
  h1 { font-size: 20px; margin: 0 0 4px; letter-spacing: -0.01em; }
  h2 { font-size: 15px; margin: 32px 0 8px; letter-spacing: -0.01em; }
  .meta, .sub, .rowcount, .empty { color: var(--muted); font-size: 13px; margin: 4px 0; }
  nav { margin: 16px 0 0; display: flex; flex-wrap: wrap; gap: 8px; }
  nav a {
    font-size: 12px; color: var(--muted); text-decoration: none;
    border: 1px solid var(--border); border-radius: 999px; padding: 3px 10px;
  }
  nav a:hover { color: var(--text); border-color: var(--muted); }
  .scroll { overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
  table { border-collapse: collapse; width: 100%; font-size: 13px; }
  th, td {
    text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--border);
    white-space: nowrap; max-width: 520px; overflow: hidden; text-overflow: ellipsis;
  }
  th { background: var(--panel); font-weight: 600; position: sticky; top: 0; }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr:hover td { background: var(--panel); }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  .bars { display: flex; flex-direction: column; gap: 3px; }
  .bar-row { display: grid; grid-template-columns: 92px 1fr 80px; align-items: center; gap: 10px; font-size: 12px; }
  .bar-label { color: var(--muted); font-variant-numeric: tabular-nums; }
  .bar-track { background: var(--accent-soft); border-radius: 3px; height: 14px; }
  .bar-fill { display: block; background: var(--accent); border-radius: 3px; height: 14px; }
  .bar-value { text-align: right; font-variant-numeric: tabular-nums; }
  footer { margin-top: 48px; padding-top: 16px; border-top: 1px solid var(--border); color: var(--muted); font-size: 12px; }
  code { background: var(--panel); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>S3 write attribution</h1>
  <p class="meta">Generated $generated &middot; trailing $window days &middot;
     source <code>$database</code></p>
  <nav>$nav</nav>
</header>
$trend
$sections
<footer>
  Derived from CloudTrail S3 object-level data events, rolled up daily into
  <code>$database.$rollup</code>. Re-run the underlying queries in the
  <code>$workgroup</code> Athena workgroup, or drill into individual API calls with the
  <code>forensic_drilldown</code> saved query.
</footer>
</div>
</body>
</html>
"""
)


def do_report(event, context):
    names = event.get("queries") or REPORT_QUERIES
    if not names:
        # An empty list renders a header-only page that looks like a quiet day.
        # That is how the scheduled report shipped for its first week (#776):
        # REPORT_QUERIES was never wired, and every run "succeeded".
        raise ValueError(
            "report mode has no queries to run: REPORT_QUERIES is empty and the "
            "event carries no 'queries'"
        )
    window = int(event.get("window_days", REPORT_WINDOW_DAYS))

    sections, trend, nav = [], "", []
    for name in names:
        try:
            qid = run_query(read_sql(name), context=context, label=name)
            columns, rows = fetch_results(qid)
        except Exception as exc:  # one bad query should not kill the report
            LOG.exception("query %s failed", name)
            sections.append(
                f'<section id="{html.escape(name)}"><h2>{html.escape(_TITLES.get(name, name))}</h2>'
                f'<p class="empty">Query failed: {html.escape(str(exc))}</p></section>'
            )
            nav.append((name, _TITLES.get(name, name)))
            continue

        if name == "daily_volume":
            trend = render_trend(columns, rows)
            nav.append(("trend", "Writes per day"))
        sections.append(render_table(name, columns, rows))
        nav.append((name, _TITLES.get(name, name)))

    page = _PAGE.substitute(
        generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        window=window,
        database=DATABASE,
        rollup=os.environ.get("ROLLUP_TABLE", "daily_object_writes"),
        workgroup=WORKGROUP,
        nav="".join(
            f'<a href="#{html.escape(a)}">{html.escape(t)}</a>' for a, t in nav
        ),
        trend=trend,
        sections="".join(sections),
    )

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H%M")
    latest = f"{REPORT_PREFIX}index.html"
    archive = f"{REPORT_PREFIX}history/{stamp}.html"
    for key in (latest, archive):
        s3.put_object(
            Bucket=REPORT_BUCKET,
            Key=key,
            Body=page.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
            ExpectedBucketOwner=BUCKET_OWNER,
        )

    LOG.info("wrote s3://%s/%s", REPORT_BUCKET, latest)
    return {
        "mode": "report",
        "report": f"s3://{REPORT_BUCKET}/{latest}",
        "queries": names,
    }


# ---------------------------------------------------------------------------


def handler(event, context):
    event = event or {}
    mode = event.get("mode", DEFAULT_MODE)
    LOG.info("mode=%s event=%s", mode, json.dumps(event)[:512])

    if mode == "rollup":
        return do_rollup(event, context)
    if mode == "report":
        return do_report(event, context)
    raise ValueError(f"unknown mode {mode!r}; expected 'rollup' or 'report'")
