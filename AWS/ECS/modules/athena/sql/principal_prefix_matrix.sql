-- The "from where" view: which principal writes into which prefix. A principal
-- appearing against a prefix it has no business touching is the finding.
-- Window: last ${window_days} days.
SELECT
  bucket_name,
  key_prefix,
  principal_arn,
  principal_type,
  sum(writes)                AS writes,
  count(DISTINCT object_key) AS distinct_keys,
  count(DISTINCT dt)         AS active_days,
  arbitrary(sample_source_ip) AS sample_source_ip,
  min(first_seen)            AS first_write,
  max(last_seen)             AS last_write
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY bucket_name, key_prefix, principal_arn, principal_type
ORDER BY writes DESC
LIMIT ${top_n}
