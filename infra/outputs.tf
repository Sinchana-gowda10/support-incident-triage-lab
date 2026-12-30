output "bucket" {
  value = aws_s3_bucket.data.bucket
}

output "tables" {
  value = [aws_dynamodb_table.employees.name, aws_dynamodb_table.travel.name, aws_dynamodb_table.file_registry.name]
}

output "travel_indexes" {
  value = [for i in aws_dynamodb_table.travel.global_secondary_index : i.name]
}

output "alarms" {
  value = concat(
    [for a in aws_cloudwatch_metric_alarm.count : a.alarm_name],
    [aws_cloudwatch_metric_alarm.latency_p95.alarm_name, aws_cloudwatch_metric_alarm.data_stale.alarm_name],
  )
}
