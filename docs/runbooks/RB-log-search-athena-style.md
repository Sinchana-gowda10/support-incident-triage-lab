# RB-log-search-athena-style - SQL over logs and files in S3

Use when: you need trends across many requests or files (error rates by route, 401 spikes, latency
percentiles, duplicate files) rather than a single event. Related: RB-cloudwatch-logs-triage.

> In this lab the queries are **Athena-style SQL** (Presto syntax) run locally with DuckDB over files
> downloaded from the emulated S3 bucket. Amazon Athena itself is not used. The DDL in
> `sql/athena/ddl/` shows how the same tables would be declared in real Athena.

## Data layout
| Table | S3 location | Partition |
|---|---|---|
| `api_logs` | `s3://triage-lab-data/logs/api/dt=YYYY-MM-DD/*.jsonl` | `dt` |
| `travel_raw` | `s3://triage-lab-data/raw/travel/dt=YYYY-MM-DD/*.csv` | `dt` (delivery date) |

`"$path"` (Athena pseudo-column) holds each row's source object.

## Steps
1. Refresh: export logs to S3 and pull partitions locally
   `python -c "from triage_lab import config; config.apply_local_defaults(); from triage_lab import athena; print(athena.refresh())"`
   (also done automatically by `python -m triage_lab report`).
2. Run a query: `athena.run_query("a03_latency_p95_by_route.sql", out_dir=Path("evidence/x"))`.
3. Always filter on the partition (`WHERE dt >= '2026-12-01'`) on real Athena to limit scanned data.

## Query catalogue (`sql/athena/`)
| File | Question it answers |
|---|---|
| a01_errors_by_route.sql | Which routes / error codes are failing, per build? |
| a02_401_spike_by_minute.sql | Did 401s jump at a point in time (deploy) and for which client? |
| a03_latency_p95_by_route.sql | p50/p95 latency per route (performance incidents) |
| a04_duplicate_file_detection.sql | Same batch file archived under more than one partition |
| a05_duplicate_booking_refs.sql | Booking refs present in more than one delivered file |
| a06_validation_errors_by_client.sql | 422s by client and error code (integration breakage) |

## Presto -> DuckDB notes
`approx_percentile` and `from_iso8601_timestamp` are mapped by small DuckDB macros in
`triage_lab/athena.py`; the query text stays Athena-compatible.

## Linux on-call toolkit (v2.0.0)

Run from the repository root on the on-call host (Linux, or Git Bash on Windows). Exit codes are listed in each script's `--help`.

```bash
# Latency per route without SQL: p50 / p95 / max (nearest rank) from the raw request logs
scripts/oncall/log_triage.sh -d logs --last 60 --route /employees

# Is the p95 alert firing? (api-p95-latency-high: /employees p95 > 1500 ms over >= 20 requests in 5 min)
python -m triage_lab alerts --logs logs
python -m triage_lab slo-report --logs logs --json slo.json   # latency_p95 SLO: 95% of requests <= 1000 ms

# Which DynamoDB operation served the slow requests? (Scan = INC-006 pattern, Query = expected)
jq -r 'select(.route == "/employees/{employee_id}/travel") | [.ddb_op, .ddb_scanned, .latency_ms] | @tsv' \
   logs/api_*.jsonl | sort | uniq -c | sort -rn | head

# Host resources while it is slow (CPU / memory of uvicorn and moto, free disk)
scripts/oncall/sysinfo.sh --ports api:8000,moto:5001
```
Use the SQL catalogue below for trends over days; use the toolkit for the current incident window.
