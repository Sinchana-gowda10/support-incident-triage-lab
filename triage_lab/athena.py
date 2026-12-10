"""Athena-style SQL over files in (emulated) S3, executed locally with DuckDB.

Flow: API logs (logs/*.jsonl) are exported to s3://triage-lab-data/logs/api/dt=YYYY-MM-DD/,
SFTP batches are already archived under s3://triage-lab-data/raw/travel/dt=YYYY-MM-DD/.
Both prefixes are downloaded to data/athena_cache and exposed to DuckDB as the
tables api_logs and travel_raw (hive partition column dt, Athena "$path" column).
The SQL in sql/athena/*.sql is written in Athena/Presto style; a few small
macros map Presto function names onto DuckDB equivalents. This is NOT Amazon
Athena - it is the same SQL style run locally.
"""
from __future__ import annotations

import csv
import json
import shutil
from collections import defaultdict
from pathlib import Path

import duckdb

from . import aws, config

PRESTO_COMPAT = [
    "CREATE OR REPLACE MACRO approx_percentile(x, p) AS quantile_cont(x, p)",
    "CREATE OR REPLACE MACRO from_iso8601_timestamp(s) AS CAST(replace(CAST(s AS VARCHAR), 'Z', '') AS TIMESTAMP)",
]


def export_logs_to_s3() -> dict:
    """Partition local JSONL API logs by event date and upload them to S3."""
    s3 = aws.client("s3")
    uploaded, events = 0, 0
    for path in sorted(config.LOG_DIR.glob("api_*.jsonl")):
        by_day: dict[str, list[str]] = defaultdict(list)
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            day = json.loads(line)["ts"][:10]
            by_day[day].append(line)
        for day, lines in by_day.items():
            key = f"logs/api/dt={day}/{path.stem}.jsonl"
            s3.put_object(Bucket=config.BUCKET, Key=key, Body=("\n".join(lines) + "\n").encode())
            uploaded += 1
            events += len(lines)
    return {"objects": uploaded, "events": events}


def download_prefixes(prefixes=("logs/api/", "raw/travel/")) -> dict:
    s3 = aws.client("s3")
    if config.ATHENA_CACHE.exists():
        shutil.rmtree(config.ATHENA_CACHE)
    counts = {}
    for prefix in prefixes:
        n = 0
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=config.BUCKET, Prefix=prefix):
            for obj in page.get("Contents", []):
                dest = config.ATHENA_CACHE / obj["Key"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                s3.download_file(config.BUCKET, obj["Key"], str(dest))
                n += 1
        counts[prefix] = n
    return counts


def connect(cache: Path | None = None) -> duckdb.DuckDBPyConnection:
    cache = cache or config.ATHENA_CACHE
    con = duckdb.connect()
    for stmt in PRESTO_COMPAT:
        con.execute(stmt)
    logs_glob = (cache / "logs" / "api" / "*" / "*.jsonl").as_posix()
    raw_glob = (cache / "raw" / "travel" / "*" / "*.csv").as_posix()
    root = cache.as_posix().rstrip("/") + "/"
    if list((cache / "logs" / "api").glob("*/*.jsonl")):
        con.execute(f"""
            CREATE VIEW api_logs AS
            SELECT CAST(ts AS VARCHAR) AS ts, level, request_id, method, route,
                   CAST(status AS INTEGER) AS status, CAST(latency_ms AS DOUBLE) AS latency_ms,
                   firm_id, client_id, error_code, instance,
                   CAST(dt AS VARCHAR) AS dt
            FROM read_json_auto('{logs_glob}', hive_partitioning = true, union_by_name = true,
                                format = 'newline_delimited')
        """)
    if list((cache / "raw" / "travel").glob("*/*.csv")):
        con.execute(f"""
            CREATE VIEW travel_raw AS
            SELECT booking_ref, firm_id, employee_id, country, start_date, end_date, purpose,
                   CAST(dt AS VARCHAR) AS dt,
                   's3://{config.BUCKET}/' || replace(replace(filename, '\\', '/'), '{root}', '') AS "$path"
            FROM read_csv('{raw_glob}', header = true, all_varchar = true, filename = true,
                          hive_partitioning = true, union_by_name = true)
        """)
    return con


def run_sql(con: duckdb.DuckDBPyConnection, path: Path) -> tuple[list[str], list[tuple]]:
    cur = con.execute(path.read_text(encoding="utf-8"))
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


def run_query(name: str, out_dir: Path | None = None, con=None) -> tuple[list[str], list[tuple]]:
    con = con or connect()
    path = config.SQL_DIR / "athena" / name
    cols, rows = run_sql(con, path)
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / (path.stem + ".csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            w.writerows(rows)
    return cols, rows


def refresh() -> dict:
    """Export logs to S3 and pull the partitioned prefixes back down for querying."""
    exported = export_logs_to_s3()
    downloaded = download_prefixes()
    return {"exported": exported, "downloaded": downloaded}
