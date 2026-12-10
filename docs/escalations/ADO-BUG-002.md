# ADO-BUG-002 - Employee travel lookup scans the whole DynamoDB table

| Field | Value |
|---|---|
| Work item type | Bug |
| Title | [PERF][P3] GET /employees/{id}/travel uses Scan + filter instead of GSI Query |
| Area path | MobilityTrack\API\Employees |
| Severity | 3 - Medium |
| Priority | 2 |
| State | Closed (fixed by CHG-006) |
| Linked | INC-006, CHG-006, KB-006 |
| Raised by | Tier 1.5 application support |
| Assigned to | Tier 2 / API team |
| Tags | performance; dynamodb; regression; cost |

## Repro steps
1. Token for `ald-admin`.
2. Call `GET /employees/{id}/travel` for 60 different ALD employees (warm-up 5 first).
3. Record response times; check the request log fields `ddb_op` and `ddb_scanned` in CloudWatch Logs
   (`/triage-lab/api`) or the Athena-style query `sql/athena/a03_latency_p95_by_route.sql`.

## Expected
Lookup reads only the employee's own items via the GSI `firm-employee-index`
(partition key `firm_id#employee_id`); latency independent of total table size.

## Actual (measured, 60 requests per build)
| Metric | Faulted build (Scan) | Fixed build (Query) |
|---|---|---|
| Client p50 | 4753.3 ms | 614.2 ms |
| Client p95 | 5510.9 ms | 705.1 ms |
| Max | 9606.9 ms | 807.8 ms |
| Items read per request | 20495 | 10.3 |

Absolute numbers come from moto (local emulator), which iterates items in Python even for a
Query; the items-read difference (about 2,000x fewer) is what drives latency and read-capacity cost
on real DynamoDB.

## Evidence
`evidence/INC-006/drill_result.json`, `evidence/INC-006/athena/a03_latency_p95_by_route.csv`.

## Business impact
Slow pages for all firms' users, integration timeouts, and read cost growing with the total table size
(every lookup reads all firms' data, which is also a tenant-isolation smell).

## Resolution
Fixed in CHG-006: `KeyConditionExpression` on the tenant-scoped GSI. `tests/test_query_path.py`
asserts that Query (not Scan) is called and that only matching items are read.
