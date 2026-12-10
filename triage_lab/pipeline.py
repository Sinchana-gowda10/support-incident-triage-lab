"""Seed and ingest steps."""
from __future__ import annotations

import csv
import shutil
import time

from . import aws, config, datagen, infra, loader, replica, sftp_client


def reset_environment() -> None:
    """Drop lab tables, empty the bucket and clear local runtime data (lab only)."""
    ddb = aws.client("dynamodb")
    for name in (config.EMPLOYEES_TABLE, config.TRAVEL_TABLE, config.FILE_REGISTRY_TABLE):
        if name in ddb.list_tables().get("TableNames", []):
            ddb.delete_table(TableName=name)
    s3 = aws.client("s3")
    try:
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=config.BUCKET):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                s3.delete_objects(Bucket=config.BUCKET, Delete={"Objects": keys})
    except s3.exceptions.NoSuchBucket:
        pass
    logs = aws.client("logs")
    try:
        logs.delete_log_group(logGroupName=config.LOG_GROUP)
    except logs.exceptions.ResourceNotFoundException:
        pass
    for d in (config.SFTP_ROOT / "inbound", config.SFTP_ROOT / "processed", config.SFTP_ROOT / "rejected",
              config.LOG_DIR, config.ATHENA_CACHE):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)


def seed() -> dict:
    t0 = time.perf_counter()
    reset_environment()
    manifest = datagen.generate()
    infra.bootstrap()
    with open(config.SEED_DIR / "employees.csv", encoding="utf-8") as fh:
        employees = list(csv.DictReader(fh))
    with aws.table(config.EMPLOYEES_TABLE).batch_writer() as bw:
        for e in employees:
            bw.put_item(Item=e)
    n = 0
    with open(config.SEED_DIR / "travel_history.csv", encoding="utf-8") as fh:
        with aws.table(config.TRAVEL_TABLE).batch_writer(overwrite_by_pkeys=["record_id"]) as bw:
            for row in csv.DictReader(fh):
                row["firm_employee"] = f"{row['firm_id']}#{row['employee_id']}"
                bw.put_item(Item=row)
                n += 1
    manifest["dynamodb_loaded"] = {"employees": len(employees), "travel_history": n}
    manifest["seconds"] = round(time.perf_counter() - t0, 1)
    return manifest


def ingest() -> dict:
    """Upstream feed uploads the daily batches over SFTP; loader + replica sync follow."""
    t0 = time.perf_counter()
    files = sorted((config.SEED_DIR / "sftp_batches").glob("*.csv"))
    uploaded = sftp_client.upload(files)
    results = loader.process_inbound()
    sync = replica.sync()
    return {
        "sftp_uploaded": len(uploaded),
        "loaded": [{k: r[k] for k in ("file", "status", "rows_loaded", "s3_key")} for r in results],
        "rows_loaded": sum(r["rows_loaded"] for r in results),
        "replica": sync,
        "seconds": round(time.perf_counter() - t0, 1),
    }
