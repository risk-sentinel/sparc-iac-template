
###############################################################################
# s3-write-metrics rollup failure alarm (#756)
###############################################################################

resource "aws_cloudwatch_metric_alarm" "write_metrics_lambda_errors" {
  count = var.enable_s3_write_metrics ? 1 : 0

  alarm_name          = "${var.write_metrics_name_prefix}-function-errors"
  alarm_description   = "The S3 write-attribution rollup or report failed."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = var.write_metrics_alarm_sns_topic_arns
  ok_actions          = var.write_metrics_alarm_sns_topic_arns

  dimensions = {
    FunctionName = var.write_metrics_function_name
  }
}
