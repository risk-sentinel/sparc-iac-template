-- Principals that wrote to a bucket in the last ${window_days} days and had not
-- written to it in the 90 days before that. A cheap, explainable baseline
-- deviation - no ML, no tuning, and it survives an auditor asking how it works.
-- window_start is computed once in a CTE rather than repeated in three
-- predicates: the three must agree for the "new writer" comparison to mean
-- anything, and repeating the expression is how they drift apart.
WITH bounds AS (
  SELECT
    cast(current_date - interval '${window_days}' day AS varchar) AS window_start,
    cast(current_date - interval '90' day AS varchar)             AS baseline_start
),
recent AS (
  SELECT DISTINCT bucket_name, principal_arn, principal_type
  FROM "${db}"."${rollup}"
  WHERE dt >= (SELECT window_start FROM bounds)
),
baseline AS (
  SELECT DISTINCT bucket_name, principal_arn
  FROM "${db}"."${rollup}"
  WHERE dt <  (SELECT window_start FROM bounds)
    AND dt >= (SELECT baseline_start FROM bounds)
),
detail AS (
  SELECT
    bucket_name,
    principal_arn,
    sum(writes)                 AS writes,
    count(DISTINCT object_key)  AS distinct_keys,
    arbitrary(sample_source_ip) AS sample_source_ip,
    min(first_seen)             AS first_write,
    max(last_seen)              AS last_write
  FROM "${db}"."${rollup}"
  WHERE dt >= (SELECT window_start FROM bounds)
  GROUP BY bucket_name, principal_arn
)
SELECT
  r.bucket_name,
  r.principal_arn,
  r.principal_type,
  d.writes,
  d.distinct_keys,
  d.sample_source_ip,
  d.first_write,
  d.last_write
FROM recent r
LEFT JOIN baseline b
  ON b.bucket_name = r.bucket_name
 AND b.principal_arn = r.principal_arn
JOIN detail d
  ON d.bucket_name = r.bucket_name
 AND d.principal_arn = r.principal_arn
WHERE b.principal_arn IS NULL
ORDER BY d.writes DESC
LIMIT ${top_n}
