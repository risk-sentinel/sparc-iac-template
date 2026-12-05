-- Keys being rewritten over and over. High churn on a single key usually means a
-- job with no idempotency guard, a retry storm, or two writers fighting over the
-- same object - all of which cost money in PUT requests and version storage.
-- Window: last ${window_days} days.
SELECT
  bucket_name,
  object_key,
  sum(writes)                                     AS writes,
  count(DISTINCT dt)                              AS active_days,
  round(1.0 * sum(writes) / count(DISTINCT dt), 1) AS writes_per_active_day,
  count(DISTINCT principal_arn)                   AS principals,
  array_join(array_sort(array_agg(DISTINCT principal_arn)), ' | ') AS principal_list
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY bucket_name, object_key
HAVING sum(writes) > count(DISTINCT dt) * 5
ORDER BY writes_per_active_day DESC
LIMIT ${top_n}
