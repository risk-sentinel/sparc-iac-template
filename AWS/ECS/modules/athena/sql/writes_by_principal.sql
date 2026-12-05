-- Who is writing, and how much. principal_arn is the role or user, so a fleet of
-- EC2 instances sharing an instance profile collapses into one row - which is
-- usually what you want for a scorecard.
-- Window: last ${window_days} days.
SELECT
  principal_arn,
  principal_type,
  principal_account,
  sum(writes)                     AS writes,
  sum(failed_writes)              AS failed_writes,
  sum(bytes_in)                   AS bytes_in,
  count(DISTINCT object_key)      AS distinct_keys,
  count(DISTINCT bucket_name)     AS buckets,
  count(DISTINCT dt)              AS active_days,
  max(distinct_source_ips)        AS max_daily_source_ips,
  arbitrary(sample_user_agent)    AS sample_user_agent,
  max(last_seen)                  AS last_write
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY principal_arn, principal_type, principal_account
ORDER BY writes DESC
LIMIT ${top_n}
