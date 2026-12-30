# Alarms are derived from monitoring/slo.yaml, the same file the Python rule engine reads, so a
# threshold is changed in one place only.
locals {
  slo   = yamldecode(file("${path.module}/../monitoring/slo.yaml"))
  rules = { for r in local.slo.alerts : r.id => r }

  count_metrics = {
    "api-5xx-spike" = { metric = "Api5xxCount", filter = "api-5xx-count", pattern = "{ $.status >= 500 }" }
    "api-401-spike" = { metric = "Api401Count", filter = "api-401-count", pattern = "{ $.status = 401 }" }
  }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = var.log_group
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_metric_filter" "count" {
  for_each       = local.count_metrics
  name           = each.value.filter
  log_group_name = aws_cloudwatch_log_group.api.name
  pattern        = each.value.pattern

  metric_transformation {
    name      = each.value.metric
    namespace = "TriageLab/Api"
    value     = "1"
  }
}

resource "aws_cloudwatch_log_metric_filter" "latency" {
  name           = "api-latency-ms"
  log_group_name = aws_cloudwatch_log_group.api.name
  pattern        = "{ $.latency_ms = * }"

  metric_transformation {
    name      = "ApiLatencyMs"
    namespace = "TriageLab/Api"
    value     = "$.latency_ms"
  }
}

# "N or more in the window" rules (5xx and 401 spikes)
resource "aws_cloudwatch_metric_alarm" "count" {
  for_each            = local.count_metrics
  alarm_name          = local.rules[each.key].cloudwatch_alarm
  alarm_description   = local.rules[each.key].description
  namespace           = "TriageLab/Api"
  metric_name         = each.value.metric
  statistic           = "Sum"
  period              = local.rules[each.key].window_minutes * 60
  evaluation_periods  = 1
  threshold           = local.rules[each.key].threshold
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  lifecycle {
    ignore_changes = [tags, tags_all] # LocalStack does not store alarm tags, so every plan would show drift
  }
}

resource "aws_cloudwatch_metric_alarm" "latency_p95" {
  alarm_name          = local.rules["api-p95-latency-high"].cloudwatch_alarm
  alarm_description   = local.rules["api-p95-latency-high"].description
  namespace           = "TriageLab/Api"
  metric_name         = "ApiLatencyMs"
  extended_statistic  = "p95"
  period              = local.rules["api-p95-latency-high"].window_minutes * 60
  evaluation_periods  = 1
  threshold           = local.rules["api-p95-latency-high"].threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  lifecycle {
    ignore_changes = [tags, tags_all] # LocalStack does not store alarm tags, so every plan would show drift
  }
}

resource "aws_cloudwatch_metric_alarm" "data_stale" {
  alarm_name          = local.rules["data-stale"].cloudwatch_alarm
  alarm_description   = local.rules["data-stale"].description
  namespace           = "TriageLab/Data"
  metric_name         = "DataFreshnessHours"
  statistic           = "Maximum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = local.rules["data-stale"].threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching"

  lifecycle {
    ignore_changes = [tags, tags_all]
  }
}
