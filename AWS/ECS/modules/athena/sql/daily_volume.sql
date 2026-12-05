-- Daily write volume per bucket. This is the trend line for the report header,
-- and the first place to look when the CloudTrail bill moves.
-- Window: last ${window_days} days.
SELECT
  dt,
  bucket_name,
  sum(writes)                   AS writes,
  sum(failed_writes)            AS failed_writes,
  sum(bytes_in)                 AS bytes_in,
  count(DISTINCT object_key)    AS distinct_keys,
  count(DISTINCT principal_arn) AS principals
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY dt, bucket_name
ORDER BY dt DESC, writes DESC
