-- Write volume by key prefix. Use this rather than top keys when the bucket has
-- high key cardinality (date-partitioned data, per-request objects, and so on),
-- because individual keys are written once each and tell you nothing.
-- Window: last ${window_days} days.
SELECT
  bucket_name,
  key_prefix,
  sum(writes)                   AS writes,
  count(DISTINCT object_key)    AS distinct_keys,
  sum(bytes_in)                 AS bytes_in,
  count(DISTINCT principal_arn) AS principals,
  max(last_seen)                AS last_write
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY bucket_name, key_prefix
ORDER BY writes DESC
LIMIT ${top_n}
