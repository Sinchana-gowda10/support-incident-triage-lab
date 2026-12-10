"""Create the AWS resources the lab needs (idempotent).

Works against moto locally and against a real AWS account unchanged.
"""
from __future__ import annotations

from botocore.exceptions import ClientError

from . import aws, config

METRIC_FILTERS = [
    # (filter name, pattern, metric). JSON patterns are what real CloudWatch evaluates.
    ("api-401-count", '{ $.status = 401 }', "Api401Count"),
    ("api-5xx-count", '{ $.status >= 500 }', "Api5xxCount"),
    ("api-422-count", '{ $.status = 422 }', "Api422Count"),
]


def ensure_tables() -> None:
    ddb = aws.client("dynamodb")
    existing = set(ddb.list_tables().get("TableNames", []))
    if config.EMPLOYEES_TABLE not in existing:
        ddb.create_table(
            TableName=config.EMPLOYEES_TABLE,
            KeySchema=[{"AttributeName": "employee_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "employee_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
    if config.TRAVEL_TABLE not in existing:
        ddb.create_table(
            TableName=config.TRAVEL_TABLE,
            KeySchema=[{"AttributeName": "record_id", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "record_id", "AttributeType": "S"},
                {"AttributeName": "firm_id", "AttributeType": "S"},
                {"AttributeName": "firm_employee", "AttributeType": "S"},
                {"AttributeName": "start_date", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {   # tenant-scoped lookup: partition key is firm_id + employee_id ("ALD#E00003")
                    "IndexName": config.TRAVEL_GSI,
                    "KeySchema": [
                        {"AttributeName": "firm_employee", "KeyType": "HASH"},
                        {"AttributeName": "start_date", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {   # firm-level report
                    "IndexName": config.FIRM_GSI,
                    "KeySchema": [{"AttributeName": "firm_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
            BillingMode="PAY_PER_REQUEST",
        )
    if config.FILE_REGISTRY_TABLE not in existing:
        ddb.create_table(
            TableName=config.FILE_REGISTRY_TABLE,
            KeySchema=[{"AttributeName": "sha256", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "sha256", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )


def ensure_bucket() -> None:
    s3 = aws.client("s3")
    try:
        s3.head_bucket(Bucket=config.BUCKET)
    except ClientError:
        s3.create_bucket(
            Bucket=config.BUCKET,
            CreateBucketConfiguration={"LocationConstraint": config.aws_region()},
        )


def ensure_log_group() -> dict:
    logs = aws.client("logs")
    groups = logs.describe_log_groups(logGroupNamePrefix=config.LOG_GROUP).get("logGroups", [])
    if not any(g["logGroupName"] == config.LOG_GROUP for g in groups):
        logs.create_log_group(logGroupName=config.LOG_GROUP)
        logs.put_retention_policy(logGroupName=config.LOG_GROUP, retentionInDays=30)
    result = {"metric_filters": [], "alarms": []}
    for name, pattern, metric in METRIC_FILTERS:
        logs.put_metric_filter(
            logGroupName=config.LOG_GROUP,
            filterName=name,
            filterPattern=pattern,
            metricTransformations=[
                {"metricName": metric, "metricNamespace": "TriageLab/Api", "metricValue": "1"}
            ],
        )
        result["metric_filters"].append(name)
    cw = aws.client("cloudwatch")
    for metric, threshold in (("Api401Count", 20), ("Api5xxCount", 5)):
        alarm = f"triage-lab-{metric}-high"
        cw.put_metric_alarm(
            AlarmName=alarm,
            Namespace="TriageLab/Api",
            MetricName=metric,
            Statistic="Sum",
            Period=300,
            EvaluationPeriods=1,
            Threshold=threshold,
            ComparisonOperator="GreaterThanThreshold",
            TreatMissingData="notBreaching",
            AlarmDescription=f"Tier 1.5 page: {metric} above {threshold} in 5 minutes",
        )
        result["alarms"].append(alarm)
    return result


def bootstrap() -> dict:
    ensure_tables()
    ensure_bucket()
    return ensure_log_group()
