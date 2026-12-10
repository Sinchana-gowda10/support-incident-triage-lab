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
