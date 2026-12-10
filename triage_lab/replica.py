"""PostgreSQL reporting replica (embedded via pgserver) + DynamoDB -> PG sync.

The replica is what reporting and the 183-day flags run on. Validation SQL in
sql/validation and safe-fix scripts in sql/fixes target it.

pgserver (PostgreSQL 16 binaries shipped in a pip wheel) started on the build
machine, so no SQLite fallback was needed. Point REPLICA_URI at any other
PostgreSQL server to use it instead of the embedded one.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path



def _prefer_bundled_libpq() -> None:
    """Use psycopg's pure-Python implementation with the libpq.dll shipped by pgserver.

    On the build laptop Windows Application Control blocks the DLL inside the
    psycopg-binary wheel, while pgserver's PostgreSQL binaries are allowed.
    """
    if os.environ.get("PSYCOPG_IMPL"):
        return
    try:
        from pgserver.postgres_server import POSTGRES_BIN_PATH
    except Exception:
        return
    os.environ["PSYCOPG_IMPL"] = "python"
    os.environ["PATH"] = str(POSTGRES_BIN_PATH) + os.pathsep + os.environ.get("PATH", "")


_prefer_bundled_libpq()

import psycopg  # noqa: E402

from . import aws, config  # noqa: E402

URI_FILE = config.RUN_DIR / "pg_uri.txt"

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    employee_id   text PRIMARY KEY,
    firm_id       text NOT NULL,
    full_name     text,
    home_country  text,
    department    text,
    status        text
);
CREATE TABLE IF NOT EXISTS travel_records (
    record_id     text PRIMARY KEY,
    firm_id       text NOT NULL,
    employee_id   text NOT NULL,
    country       char(2) NOT NULL,
    start_date    date NOT NULL,
    end_date      date NOT NULL,
    purpose       text,
    source        text,
    source_file   text,
    booking_ref   text,
    loaded_at     timestamptz
);
CREATE INDEX IF NOT EXISTS ix_travel_emp ON travel_records (employee_id, country, start_date);
CREATE INDEX IF NOT EXISTS ix_travel_firm ON travel_records (firm_id);
CREATE TABLE IF NOT EXISTS file_registry (
    sha256          text PRIMARY KEY,
    filename        text,
    first_delivery  date,
    last_delivery   date,
    rows_per_load   int,
    load_count      int,
    skipped_count   int,
    status          text,
    first_loaded_at timestamptz,
    s3_key          text
);
"""


# --------------------------------------------------------------------------
# Server management
# --------------------------------------------------------------------------
def start_server(pgdata: Path | None = None) -> str:
    """Start (or reuse) the embedded PostgreSQL server; it keeps running after exit."""
    import pgserver

    pgdata = pgdata or config.PGDATA_DIR
    pgdata.parent.mkdir(parents=True, exist_ok=True)
    srv = pgserver.get_server(pgdata, cleanup_mode=None)
    uri = srv.get_uri()
    if pgdata == config.PGDATA_DIR:
        config.RUN_DIR.mkdir(parents=True, exist_ok=True)
        URI_FILE.write_text(uri, encoding="utf-8")
    return uri


def stop_server(pgdata: Path | None = None) -> str:
    from pgserver.postgres_server import POSTGRES_BIN_PATH

    pgdata = pgdata or config.PGDATA_DIR
    if not (pgdata / "postmaster.pid").exists():
        return "not running"
    out = subprocess.run([str(POSTGRES_BIN_PATH / "pg_ctl"), "-D", str(pgdata), "stop", "-m", "fast"],
                         capture_output=True, text=True)
    URI_FILE.unlink(missing_ok=True)
    return (out.stdout + out.stderr).strip()


def uri() -> str:
    if os.environ.get("REPLICA_URI"):
        return os.environ["REPLICA_URI"]
    if URI_FILE.exists():
        return URI_FILE.read_text(encoding="utf-8").strip()
    return start_server()


def connect(dsn: str | None = None) -> psycopg.Connection:
    return psycopg.connect(dsn or uri(), autocommit=True)


def backend() -> str:
    try:
        with connect() as conn:
            return conn.execute("select version()").fetchone()[0]
    except Exception as exc:  # pragma: no cover
        return f"unavailable: {exc!r}"


# --------------------------------------------------------------------------
# Sync DynamoDB -> PostgreSQL (full refresh, the replica is read-only for apps)
# --------------------------------------------------------------------------
def _scan_all(table_name: str) -> list[dict]:
    table = aws.table(table_name)
    items, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def sync(dsn: str | None = None) -> dict:
    employees = _scan_all(config.EMPLOYEES_TABLE)
    travel = _scan_all(config.TRAVEL_TABLE)
    registry = _scan_all(config.FILE_REGISTRY_TABLE)
    with connect(dsn) as conn:
        conn.execute(SCHEMA)
        with conn.transaction():
            conn.execute("TRUNCATE employees, travel_records, file_registry")
            with conn.cursor() as cur:
                with cur.copy("COPY employees (employee_id, firm_id, full_name, home_country, department, status) FROM STDIN") as cp:
                    for e in employees:
                        cp.write_row([e["employee_id"], e["firm_id"], e.get("full_name"), e.get("home_country"),
                                      e.get("department"), e.get("status")])
                with cur.copy("COPY travel_records (record_id, firm_id, employee_id, country, start_date, end_date, "
                              "purpose, source, source_file, booking_ref, loaded_at) FROM STDIN") as cp:
                    for t in travel:
                        cp.write_row([t["record_id"], t["firm_id"], t["employee_id"], t["country"], t["start_date"],
                                      t["end_date"], t.get("purpose"), t.get("source"), t.get("source_file"),
                                      t.get("booking_ref"), t.get("loaded_at")])
                with cur.copy("COPY file_registry (sha256, filename, first_delivery, last_delivery, rows_per_load, "
                              "load_count, skipped_count, status, first_loaded_at, s3_key) FROM STDIN") as cp:
                    for r in registry:
                        cp.write_row([r["sha256"], r.get("filename"), r.get("delivery_date"),
                                      r.get("last_delivery_date"), int(r.get("rows", 0)), int(r.get("load_count", 0)),
                                      int(r.get("skipped_count", 0)), r.get("status"), r.get("loaded_at"),
                                      r.get("s3_key")])
    return {"employees": len(employees), "travel_records": len(travel), "file_registry": len(registry)}


# --------------------------------------------------------------------------
# SQL helpers
# --------------------------------------------------------------------------
def query(sql: str, dsn: str | None = None) -> tuple[list[str], list[tuple]]:
    with connect(dsn) as conn:
        cur = conn.execute(sql)
        cols = [d.name for d in cur.description] if cur.description else []
        return cols, (cur.fetchall() if cur.description else [])


def run_file(path: Path, dsn: str | None = None) -> tuple[list[str], list[tuple]]:
    return query(path.read_text(encoding="utf-8"), dsn)


def run_psql_script(path: Path, dsn: str | None = None) -> tuple[int, str]:
    """Run a multi-statement fix script with psql (ON_ERROR_STOP) and return the transcript."""
    from pgserver.postgres_server import POSTGRES_BIN_PATH

    proc = subprocess.run(
        [str(POSTGRES_BIN_PATH / "psql"), "-X", "-v", "ON_ERROR_STOP=1", "-d", dsn or uri(), "-f", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, proc.stdout + proc.stderr


def validation_summary(dsn: str | None = None) -> dict:
    cols, rows = run_file(config.SQL_DIR / "validation" / "v00_data_quality_summary.sql", dsn)
    return dict(zip(cols, (int(v) if v is not None else 0 for v in rows[0])))


def to_json_rows(cols: list[str], rows: list[tuple]) -> list[dict]:
    return [dict(zip(cols, (v.isoformat() if hasattr(v, "isoformat") else v for v in r))) for r in rows]


if __name__ == "__main__":
    print(json.dumps(sync(), indent=2))
