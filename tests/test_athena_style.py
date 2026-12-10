"""Athena-style SQL (sql/athena) runs on DuckDB over an S3-like partitioned layout."""
import json

from triage_lab import athena


def _layout(root):
    logs = root / "logs" / "api" / "dt=2026-12-10"
    logs.mkdir(parents=True)
    lines = []
    for i in range(20):
        lines.append({"ts": f"2026-12-10T10:0{i % 3}:00.000Z", "level": "INFO", "request_id": str(i), "method": "GET",
                      "route": "/employees/{employee_id}/travel", "status": 200, "latency_ms": float(i + 1),
                      "firm_id": "ALD", "client_id": "ald-admin", "error_code": None, "instance": "fixed"})
    for i in range(6):
        lines.append({"ts": "2026-12-10T10:05:00.000Z", "level": "WARN", "request_id": f"x{i}", "method": "GET",
                      "route": "/employees/{employee_id}", "status": 401, "latency_ms": 2.0, "firm_id": None,
                      "client_id": None, "error_code": "AUTH_INVALID_SCHEME", "instance": "faulted"})
    lines.append({"ts": "2026-12-10T10:06:00.000Z", "level": "WARN", "request_id": "y", "method": "POST",
                  "route": "/travel", "status": 422, "latency_ms": 3.0, "firm_id": "CDP", "client_id": "cdp-hr-feed",
                  "error_code": "VALIDATION_DATE_FORMAT", "instance": "faulted"})
    (logs / "api_test.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    batch = ("booking_ref,firm_id,employee_id,country,start_date,end_date,purpose\n"
             "BK1,ALD,E1,SG,2026-08-01,2026-08-20,x\nBK2,ALD,E2,US,2026-09-01,2026-09-03,y\n")
    for dt in ("2026-12-09", "2026-12-10"):
        d = root / "raw" / "travel" / f"dt={dt}"
        d.mkdir(parents=True)
        (d / "travel_batch_20261208.csv").write_text(batch)
    d = root / "raw" / "travel" / "dt=2026-12-08"
    d.mkdir(parents=True)
    (d / "travel_batch_20261207.csv").write_text(batch.replace("BK1", "BK7").replace("BK2", "BK8"))


def test_athena_queries(tmp_path, monkeypatch):
    _layout(tmp_path)
    monkeypatch.setattr(athena.config, "ATHENA_CACHE", tmp_path)
    con = athena.connect(tmp_path)
    _, errors = athena.run_query("a01_errors_by_route.sql", con=con)
    assert ("faulted", "/employees/{employee_id}", 401, "AUTH_INVALID_SCHEME", 6) in errors
    _, spikes = athena.run_query("a02_401_spike_by_minute.sql", con=con)
    assert sum(r[-1] for r in spikes) == 6
    cols, lat = athena.run_query("a03_latency_p95_by_route.sql", con=con)
    row = dict(zip(cols, lat[0]))
    assert row["requests"] == 20 and 18 <= row["p95_ms"] <= 20 and row["p50_ms"] == 10.5
    cols, dup = athena.run_query("a04_duplicate_file_detection.sql", con=con)
    assert len(dup) == 1 and dict(zip(cols, dup[0]))["deliveries"] == 2
    _, refs = athena.run_query("a05_duplicate_booking_refs.sql", con=con)
    assert {r[0] for r in refs} == {"BK1", "BK2"}
    _, v = athena.run_query("a06_validation_errors_by_client.sql", con=con)
    assert v[0][1:4] == ("cdp-hr-feed", "VALIDATION_DATE_FORMAT", 1)


def test_path_pseudo_column_is_s3_uri(tmp_path):
    _layout(tmp_path)
    con = athena.connect(tmp_path)
    paths = {r[0] for r in con.execute('SELECT DISTINCT "$path" FROM travel_raw').fetchall()}
    assert "s3://triage-lab-data/raw/travel/dt=2026-12-09/travel_batch_20261208.csv" in paths
