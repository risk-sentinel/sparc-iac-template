-- Writes that returned an error. AccessDenied here is the interesting one: it is
-- either a broken deploy or someone probing a prefix they should not reach.
-- Window: last ${window_days} days.
SELECT
  bucket_name,
  key_prefix,
  principal_arn,
  principal_type,
  event_name,
  sum(failed_writes)          AS failed_writes,
  sum(writes)                 AS total_attempts,
  count(DISTINCT object_key)  AS distinct_keys,
  arbitrary(sample_source_ip) AS sample_source_ip,
  max(last_seen)              AS last_attempt
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
  AND failed_writes > 0
GROUP BY bucket_name, key_prefix, principal_arn, principal_type, event_name
ORDER BY failed_writes DESC
LIMIT ${top_n}
