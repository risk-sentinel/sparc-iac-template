###############################################################################
# AWS Glue Data Catalog
#
# Catalog for the s3-write-metrics analytics surface (#756): a partition-projected
# table over the existing trail's CloudTrail logs, and the Parquet rollup the
# nightly job writes. Enable-gated like every other module here, so an adopter
# that does not want the analytics surface builds no Glue resources at all.
###############################################################################

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  # .name, not .region: the estate pins AWS provider ~> 5.0 and .region is a
  # provider-6 attribute.
  region  = data.aws_region.current.name
  name    = var.name_prefix
  db_name = replace(var.name_prefix, "-", "_")

  raw_table    = "cloudtrail_s3_data_events"
  rollup_table = "daily_object_writes"

  # Where the CloudTrail JSON actually lives. The trail stores under
  # <prefix>/AWSLogs/<account-id>/... — a path built without the prefix lists
  # EMPTY rather than erroring, so the table would silently match nothing.
  # No organization_id segment: example-trail is not an organization trail.
  log_key_prefix = trimsuffix(trimprefix(var.existing_log_key_prefix, "/"), "/")
  path_root = join("/", compact([
    "s3://${var.existing_log_bucket_name}",
    local.log_key_prefix,
    "AWSLogs",
  ]))

  raw_location          = "${local.path_root}/"
  raw_location_template = "${local.path_root}/$${account_id}/CloudTrail/$${region}/$${ts}"

  rollup_location = "s3://${var.rollup_bucket_name}/rollup/${local.rollup_table}/"

  # accounts x regions is a cross product of projected partitions. S3
  # object-level events are logged in the BUCKET's region, so listing more
  # regions only makes every unfiltered query probe paths that cannot match.
  source_account_ids = length(var.source_account_ids) > 0 ? var.source_account_ids : [local.account_id]
  source_regions     = length(var.source_regions) > 0 ? var.source_regions : [local.region]
}

locals {
  # Column list is AWS's published CloudTrail schema. Keeping it complete means
  # you can drill into any field during an investigation, not just the ones the
  # rollup uses.
  cloudtrail_columns = [
    { name = "eventversion", type = "string" },
    { name = "useridentity", type = "struct<type:string,principalid:string,arn:string,accountid:string,invokedby:string,accesskeyid:string,username:string,onbehalfof:struct<userid:string,identitystorearn:string>,sessioncontext:struct<attributes:struct<mfaauthenticated:string,creationdate:string>,sessionissuer:struct<type:string,principalid:string,arn:string,accountid:string,username:string>,ec2roledelivery:string,webidfederationdata:struct<federatedprovider:string,attributes:map<string,string>>>>" },
    { name = "eventtime", type = "string" },
    { name = "eventsource", type = "string" },
    { name = "eventname", type = "string" },
    { name = "awsregion", type = "string" },
    { name = "sourceipaddress", type = "string" },
    { name = "useragent", type = "string" },
    { name = "errorcode", type = "string" },
    { name = "errormessage", type = "string" },
    { name = "requestparameters", type = "string" },
    { name = "responseelements", type = "string" },
    { name = "additionaleventdata", type = "string" },
    { name = "requestid", type = "string" },
    { name = "eventid", type = "string" },
    { name = "readonly", type = "string" },
    { name = "resources", type = "array<struct<arn:string,accountid:string,type:string>>" },
    { name = "eventtype", type = "string" },
    { name = "apiversion", type = "string" },
    { name = "recipientaccountid", type = "string" },
    { name = "serviceeventdetails", type = "string" },
    { name = "sharedeventid", type = "string" },
    { name = "vpcendpointid", type = "string" },
    { name = "vpcendpointaccountid", type = "string" },
    { name = "eventcategory", type = "string" },
    { name = "addendum", type = "struct<reason:string,updatedfields:string,originalrequestid:string,originaleventid:string>" },
    { name = "sessioncredentialfromconsole", type = "string" },
    { name = "edgedevicedetails", type = "string" },
    { name = "tlsdetails", type = "struct<tlsversion:string,ciphersuite:string,clientprovidedhostheader:string>" },
  ]

  rollup_columns = [
    { name = "bucket_name", type = "string", comment = "S3 bucket the object was written to" },
    { name = "object_key", type = "string", comment = "Full object key" },
    { name = "key_prefix", type = "string", comment = "First N path segments of the key, per key_prefix_depth" },
    { name = "principal_arn", type = "string", comment = "Role or user ARN - the durable identity, not the session" },
    { name = "principal_type", type = "string", comment = "IAMUser, AssumedRole, AWSService, Root, ..." },
    { name = "principal_account", type = "string", comment = "Account the principal belongs to" },
    { name = "actor_arn", type = "string", comment = "Session ARN, including the role session name" },
    { name = "username", type = "string", comment = "Username or role name, whichever CloudTrail supplied" },
    { name = "access_key_id", type = "string", comment = "Access key used, when the call was signed with one" },
    { name = "event_name", type = "string", comment = "PutObject, DeleteObject, CompleteMultipartUpload, ..." },
    { name = "writes", type = "bigint", comment = "Event count for this key/principal/operation on this day" },
    { name = "failed_writes", type = "bigint", comment = "Subset of writes that returned an error code" },
    { name = "bytes_in", type = "bigint", comment = "Sum of additionalEventData.bytesTransferredIn, 0 when absent" },
    { name = "distinct_source_ips", type = "bigint", comment = "Distinct source IPs for this key/principal that day" },
    { name = "sample_source_ip", type = "string", comment = "One observed source IP" },
    { name = "sample_user_agent", type = "string", comment = "One observed user agent" },
    { name = "first_seen", type = "string", comment = "Earliest eventTime in the group, ISO 8601 UTC" },
    { name = "last_seen", type = "string", comment = "Latest eventTime in the group, ISO 8601 UTC" },
  ]
}

resource "aws_glue_catalog_database" "this" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name        = local.db_name
  description = "S3 object-write attribution derived from CloudTrail data events."
}

###############################################################################
# Raw CloudTrail, read in place via partition projection.
#
# Projection means there is no crawler, no MSCK REPAIR, and no partition
# registration Lambda: Athena computes the S3 path from the WHERE clause. The
# cost of that is you must always filter on ts (and ideally region), or Athena
# will probe every projected partition.
###############################################################################

resource "aws_glue_catalog_table" "raw" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name          = local.raw_table
  database_name = aws_glue_catalog_database.this[0].name
  table_type    = "EXTERNAL_TABLE"
  description   = "Raw CloudTrail events. Filter on ts (yyyy/MM/dd) in every query."

  parameters = {
    EXTERNAL                       = "TRUE"
    classification                 = "cloudtrail"
    "projection.enabled"           = "true"
    "projection.account_id.type"   = "enum"
    "projection.account_id.values" = join(",", local.source_account_ids)
    "projection.region.type"       = "enum"
    "projection.region.values"     = join(",", local.source_regions)
    "projection.ts.type"           = "date"
    "projection.ts.format"         = "yyyy/MM/dd"
    "projection.ts.interval"       = "1"
    "projection.ts.interval.unit"  = "DAYS"
    "projection.ts.range"          = "${var.projection_start_date},NOW"
    "storage.location.template"    = local.raw_location_template
  }

  partition_keys {
    name = "account_id"
    type = "string"
  }

  partition_keys {
    name = "region"
    type = "string"
  }

  partition_keys {
    name = "ts"
    type = "string"
  }

  storage_descriptor {
    location      = local.raw_location
    input_format  = "com.amazon.emr.cloudtrail.CloudTrailInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      name                  = "cloudtrail-json"
      serialization_library = "org.apache.hive.hcatalog.data.JsonSerDe"
    }

    dynamic "columns" {
      for_each = local.cloudtrail_columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.existing_log_bucket_name != ""
      error_message = "existing_log_bucket_name is required."
    }
  }
}

###############################################################################
# The rollup: one row per (bucket, key, principal, operation) per day, Parquet.
#
# Deliberately NOT partition-projected. Athena's INSERT INTO registers new
# partitions in the Glue catalog on write, which is exactly what we want here;
# projection is a read-side convenience that adds nothing once something is
# actively writing partitions.
###############################################################################

resource "aws_glue_catalog_table" "rollup" {
  count = var.enable_s3_write_metrics ? 1 : 0

  name          = local.rollup_table
  database_name = aws_glue_catalog_database.this[0].name
  table_type    = "EXTERNAL_TABLE"
  description   = "Daily S3 write attribution. One row per bucket/key/principal/operation per day."

  parameters = {
    EXTERNAL              = "TRUE"
    classification        = "parquet"
    "parquet.compression" = "SNAPPY"
  }

  partition_keys {
    name = "dt"
    type = "string"
  }

  storage_descriptor {
    location      = local.rollup_location
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      name                  = "parquet"
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = local.rollup_columns
      content {
        name    = columns.value.name
        type    = columns.value.type
        comment = columns.value.comment
      }
    }
  }
}
