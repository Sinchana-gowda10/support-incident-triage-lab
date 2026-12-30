"""Smoke test of the Terraform-built resources on the emulator, with the lab's own code.

  python scripts/infra_smoke.py check     resources exist and match config.py / slo.yaml; loads two sample rows
  python scripts/infra_smoke.py gone      after `terraform destroy`: nothing is left
Needs AWS_ENDPOINT_URL (LocalStack: http://127.0.0.1:4566).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from triage_lab import aws, config, monitoring, repository  # noqa: E402

TABLES = (config.EMPLOYEES_TABLE, config.TRAVEL_TABLE, config.FILE_REGISTRY_TABLE)


def report(name: str, ok: bool, detail: str = "") -> bool:
    print(f"check={name} result={'PASS' if ok else 'FAIL'} {detail}".rstrip())
    return ok


def check() -> bool:
    ddb, s3, cw, logs = (aws.client(x) for x in ("dynamodb", "s3", "cloudwatch", "logs"))
    ok = report("tables", set(TABLES) <= set(ddb.list_tables()["TableNames"]), ",".join(TABLES))
    indexes = {i["IndexName"] for i in ddb.describe_table(TableName=config.TRAVEL_TABLE)["Table"]
               ["GlobalSecondaryIndexes"]}
    ok &= report("gsi", indexes == {config.TRAVEL_GSI, config.FIRM_GSI}, ",".join(sorted(indexes)))

    aws.table(config.EMPLOYEES_TABLE).put_item(Item={
        "employee_id": "E00002", "firm_id": "BRM", "full_name": "Smoke Test", "home_country": "GB",
        "department": "Sales", "status": "active"})
    aws.table(config.TRAVEL_TABLE).put_item(Item={
        "record_id": "TR-smoke", "firm_id": "BRM", "employee_id": "E00002", "firm_employee": "BRM#E00002",
        "country": "JP", "start_date": "2026-01-01", "end_date": "2026-01-10", "purpose": "smoke", "source": "smoke",
        "source_file": "", "loaded_at": "2026-01-11T00:00:00+00:00"})
    stats: dict = {}
    rows = repository.travel_for_employee("BRM", "E00002", stats)
    ok &= report("gsi_query", len(rows) == 1 and stats["ddb_op"] == "Query", str(stats))

    s3.put_object(Bucket=config.BUCKET, Key="smoke/hello.txt", Body=b"hello")
    ok &= report("s3_roundtrip", s3.get_object(Bucket=config.BUCKET, Key="smoke/hello.txt")["Body"].read() == b"hello")

    rules = {r["cloudwatch_alarm"]: r for r in monitoring.load_spec()["alerts"]}
    alarms = {a["AlarmName"]: a for a in cw.describe_alarms(AlarmNames=list(rules))["MetricAlarms"]}
    ok &= report("alarms", set(alarms) == set(rules), f"{len(alarms)}/{len(rules)}")
    ok &= report("alarm_thresholds", all(alarms[n]["Threshold"] == float(r["threshold"])
                                         for n, r in rules.items() if n in alarms))
    groups = logs.describe_log_groups(logGroupNamePrefix=config.LOG_GROUP)["logGroups"]
    filters = logs.describe_metric_filters(logGroupName=config.LOG_GROUP)["metricFilters"]
    ok &= report("log_group", len(groups) == 1 and len(filters) == 3, f"{len(filters)} metric filters")
    return ok


def gone() -> bool:
    ddb, s3, cw = (aws.client(x) for x in ("dynamodb", "s3", "cloudwatch"))
    left = [t for t in ddb.list_tables()["TableNames"] if t in TABLES]
    left += [b["Name"] for b in s3.list_buckets()["Buckets"] if b["Name"] == config.BUCKET]
    left += [a["AlarmName"] for a in cw.describe_alarms()["MetricAlarms"] if a["AlarmName"].startswith("triage-lab-")]
    return report("destroyed", not left, ",".join(left))


if __name__ == "__main__":
    config.apply_local_defaults()
    actions = {"check": check, "gone": gone}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(0 if actions[sys.argv[1]]() else 1)
