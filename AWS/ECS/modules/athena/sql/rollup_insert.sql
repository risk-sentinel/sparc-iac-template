-- ============================================================================
-- Rebuilds ONE day of the rollup from raw CloudTrail data events.
--
-- The scheduled Lambda replaces @@TS_PATH@@ (yyyy/MM/dd, the CloudTrail S3 path
-- partition) and @@DT@@ (yyyy-MM-dd, the rollup partition) before running it,
-- after deleting that day's Parquet so the rebuild is idempotent.
--
-- Grain: one row per (bucket, key, principal, operation) per day.
-- ============================================================================

INSERT INTO "${db}"."${rollup}"

WITH src AS (
  SELECT
    eventtime,
    eventname,
    nullif(errorcode, '')      AS errorcode,
    sourceipaddress,
    useragent,
    useridentity,
    requestparameters,
    additionaleventdata,
    resources
  FROM "${db}"."${raw}"
  WHERE ts = '@@TS_PATH@@'
    AND eventcategory = 'Data'
    AND eventsource   = 's3.amazonaws.com'
    AND readonly      = 'false'
),

-- requestParameters is the reliable source for bucket and key. The resource ARN
-- is the fallback for the handful of operations that do not populate it.
arns AS (
  SELECT
    src.*,
    regexp_replace(
      coalesce(
        element_at(
          transform(filter(resources, r -> r.type = 'AWS::S3::Object'), r -> r.arn),
          1
        ),
        ''
      ),
      '^arn:[a-z0-9-]+:s3:::',
      ''
    ) AS bucket_and_key
  FROM src
),

parsed AS (
  SELECT
    eventtime,
    eventname,
    errorcode,
    sourceipaddress,
    useragent,
    useridentity,
    coalesce(
      json_extract_scalar(requestparameters, '$.bucketName'),
      nullif(split_part(bucket_and_key, '/', 1), '')
    ) AS bucket_name,
    coalesce(
      json_extract_scalar(requestparameters, '$.key'),
      CASE
        WHEN strpos(bucket_and_key, '/') > 0
          THEN try(url_decode(substr(bucket_and_key, strpos(bucket_and_key, '/') + 1)))
      END
    ) AS object_key,
    try_cast(json_extract_scalar(additionaleventdata, '$.bytesTransferredIn') AS bigint) AS bytes_in
  FROM arns
),

keyed AS (
  SELECT
    bucket_name,
    object_key,
    CASE
      WHEN object_key IS NULL THEN ''
      -- Key is shallower than the requested depth: use its directory part.
      WHEN cardinality(split(object_key, '/')) <= ${prefix_depth}
        THEN array_join(
               slice(split(object_key, '/'), 1, cardinality(split(object_key, '/')) - 1),
               '/'
             )
      ELSE array_join(slice(split(object_key, '/'), 1, ${prefix_depth}), '/')
    END AS key_prefix,

    -- sessionIssuer is the durable identity for an assumed role; useridentity.arn
    -- is the ephemeral session. Keep both: you report on the first, investigate
    -- with the second.
    coalesce(
      useridentity.sessioncontext.sessionissuer.arn,
      useridentity.arn,
      useridentity.invokedby,
      'unknown'
    ) AS principal_arn,
    coalesce(useridentity.type, 'Unknown')      AS principal_type,
    coalesce(useridentity.accountid, '')        AS principal_account,
    coalesce(useridentity.arn, useridentity.invokedby, 'unknown') AS actor_arn,
    coalesce(
      useridentity.sessioncontext.sessionissuer.username,
      useridentity.username,
      useridentity.invokedby,
      ''
    ) AS username,
    coalesce(useridentity.accesskeyid, '')      AS access_key_id,

    eventname AS event_name,
    errorcode,
    sourceipaddress,
    useragent,
    bytes_in,
    eventtime
  FROM parsed
  WHERE bucket_name IS NOT NULL
)

SELECT
  bucket_name,
  object_key,
  key_prefix,
  principal_arn,
  principal_type,
  principal_account,
  actor_arn,
  username,
  access_key_id,
  event_name,
  count(*)                                        AS writes,
  count_if(errorcode IS NOT NULL)                 AS failed_writes,
  sum(coalesce(bytes_in, 0))                      AS bytes_in,
  cast(count(DISTINCT sourceipaddress) AS bigint) AS distinct_source_ips,
  arbitrary(sourceipaddress)                      AS sample_source_ip,
  arbitrary(useragent)                            AS sample_user_agent,
  min(eventtime)                                  AS first_seen,
  max(eventtime)                                  AS last_seen,
  '@@DT@@'                                        AS dt
FROM keyed
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
HAVING count(*) >= ${min_writes}
