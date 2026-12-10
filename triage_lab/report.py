"""Collect measured facts (volumes, validation results, Athena-style outputs) into evidence/report/."""
from __future__ import annotations

import json
import time

from . import athena, aws, config, replica


def _count_items(table: str) -> int:
    t = aws.table(table)
    total, kwargs = 0, {"Select": "COUNT"}
    while True:
        page = t.scan(**kwargs)
        total += page["Count"]
        if "LastEvaluatedKey" not in page:
            return total
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _count_log_events() -> dict:
    logs = aws.client("logs")
    streams, kwargs = [], {"logGroupName": config.LOG_GROUP}
    while True:
        page = logs.describe_log_streams(**kwargs)
        streams.extend(page.get("logStreams", []))
        if not page.get("nextToken"):
            break
        kwargs["nextToken"] = page["nextToken"]
    events = 0
    for s in streams:
        kw = {"logGroupName": config.LOG_GROUP, "logStreamName": s["logStreamName"], "startFromHead": True}
        while True:
            page = logs.get_log_events(**kw)
            events += len(page["events"])
            if not page["events"] or page.get("nextForwardToken") == kw.get("nextToken"):
                break
            kw["nextToken"] = page["nextForwardToken"]
    return {"log_streams": len(streams), "log_events": events}


def _s3_objects() -> dict:
    s3 = aws.client("s3")
    by_prefix: dict[str, int] = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=config.BUCKET):
        for o in page.get("Contents", []):
            top = "/".join(o["Key"].split("/")[:2])
            by_prefix[top] = by_prefix.get(top, 0) + 1
    return {"total": sum(by_prefix.values()), "by_prefix": by_prefix}


def build() -> dict:
    config.apply_local_defaults()
    out = config.EVIDENCE_DIR / "report"
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    sync = replica.sync()
    athena_info = athena.refresh()
    con = athena.connect()
    athena_results = {}
    for path in sorted((config.SQL_DIR / "athena").glob("a*.sql")):
        cols, rows = athena.run_query(path.name, out / "athena", con)
        athena_results[path.stem] = len(rows)
    con.close()
    validation = {}
    for path in sorted((config.SQL_DIR / "validation").glob("v*.sql")):
        cols, rows = replica.run_file(path)
        validation[path.stem] = len(rows) if path.stem != "v00_data_quality_summary" else dict(zip(cols, rows[0]))
    sftp = {d: len(list((config.SFTP_ROOT / d).glob("*.csv"))) for d in ("inbound", "processed", "rejected")}
    manifest = json.loads((config.SEED_DIR / "manifest.json").read_text())
    metrics = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seed_manifest": manifest,
        "dynamodb_items": {t: _count_items(t) for t in
                           (config.EMPLOYEES_TABLE, config.TRAVEL_TABLE, config.FILE_REGISTRY_TABLE)},
        "s3_objects": _s3_objects(),
        "cloudwatch": _count_log_events(),
        "sftp_files": sftp,
        "replica_rows": sync,
        "replica_backend": replica.backend(),
        "validation_rows": validation,
        "athena_style": {"refresh": athena_info, "result_rows": athena_results},
        "sql_files": {k: len(list((config.SQL_DIR / k).glob("*.sql"))) for k in ("validation", "fixes", "athena")},
        "seconds": round(time.perf_counter() - t0, 1),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    return metrics
