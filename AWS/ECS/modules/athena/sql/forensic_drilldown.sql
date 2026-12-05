-- Raw-event drilldown. The rollup answers "what and who"; this answers "exactly
-- which calls", with request ids you can hand to AWS Support or paste into an
-- incident ticket.
--
-- EDIT THE THREE PLACEHOLDERS BELOW BEFORE RUNNING.
--   ts       - CloudTrail path partition, yyyy/MM/dd (a single day, or a BETWEEN range)
--   bucket   - bucket name
--   keylike  - key or key prefix, SQL LIKE pattern
--
-- Always keep the ts predicate. Without it Athena probes every projected
-- partition and the workgroup's scan cutoff will kill the query.
SELECT
  eventtime,
  eventname,
  json_extract_scalar(requestparameters, '$.bucketName') AS bucket_name,
  json_extract_scalar(requestparameters, '$.key')        AS object_key,
  useridentity.type                                      AS principal_type,
  coalesce(
    useridentity.sessioncontext.sessionissuer.arn,
    useridentity.arn
  )                                                      AS principal_arn,
  useridentity.arn                                       AS actor_arn,
  useridentity.accesskeyid                               AS access_key_id,
  useridentity.sessioncontext.attributes.mfaauthenticated AS mfa,
  sourceipaddress,
  vpcendpointid,
  useragent,
  errorcode,
  errormessage,
  eventid,
  requestid
FROM "${db}"."${raw}"
WHERE ts = '2026/09/15'                       -- <-- edit
  AND eventcategory = 'Data'
  AND eventsource   = 's3.amazonaws.com'
  AND readonly      = 'false'
  AND json_extract_scalar(requestparameters, '$.bucketName') = 'REPLACE_ME'  -- <-- edit
  AND json_extract_scalar(requestparameters, '$.key') LIKE '%'               -- <-- edit
ORDER BY eventtime DESC
LIMIT 500
