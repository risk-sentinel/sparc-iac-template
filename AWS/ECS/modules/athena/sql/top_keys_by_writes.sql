-- Which object keys are written to the most, and by whom.
-- Window: last ${window_days} days.
SELECT
  bucket_name,
  object_key,
  sum(writes)                                                      AS writes,
  sum(bytes_in)                                                    AS bytes_in,
  count(DISTINCT dt)                                               AS active_days,
  count(DISTINCT principal_arn)                                    AS principals,
  array_join(array_sort(array_agg(DISTINCT principal_arn)), ' | ') AS principal_list,
  max(last_seen)                                                   AS last_write
FROM "${db}"."${rollup}"
WHERE dt >= cast(current_date - interval '${window_days}' day AS varchar)
GROUP BY bucket_name, object_key
ORDER BY writes DESC
LIMIT ${top_n}
