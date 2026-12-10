# Build Report - Support Incident Triage Lab v1.0.0

All numbers below were measured in the final clean end-to-end run (`scripts/run_all.ps1`,
2026-12-10, run exit code 0) unless stated otherwise. Source files: `evidence/**/drill_result.json`,
`evidence/report/metrics.json`, `evidence/postman/newman_full.json`, `evidence/pytest/junit.xml`.

## Repository
| Item | Result |
|---|---|
| Repo | https://github.com/Sinchana-gowda10/support-incident-triage-lab (public, 17 topics) |
| Release | https://github.com/Sinchana-gowda10/support-incident-triage-lab/releases/tag/v1.0.0 |
| Commits on main | 18 (17 at tag v1.0.0, plus this wording fix) |
| Contributors API | `["Sinchana-gowda10"]` (only contributor) |
| Attribution check | `git log --format="%an <%ae>%n%b"`: 0 matches for Co-Authored / Claude / anthropic; single author `Sinchana H M <sinchanagowda2016@gmail.com>`; 0 matches in commit subjects and tracked files |
| Secret scan (files + full history) | 0 AWS access-key ids (AKIA prefix), 0 private-key blocks, no key/pem/env/db files tracked. Only `aws_secret_access_key` matches: the env-var name set to the dummy value `testing` (moto convention) in `triage_lab/config.py` and `tests/conftest.py` - not a credential |

## Tech stack and environment
| Component | Version / outcome |
|---|---|
| Python | 3.12.10 (venv, `python -m pip`, PYTHONUTF8=1) |
| FastAPI / uvicorn / pydantic | 0.166.0 / 0.56.0 / 2.14.4 |
| boto3 / moto[server] | 1.44.22 / 5.2.7 - moto server on 127.0.0.1:5001, region ap-south-1, dummy creds |
| PostgreSQL | **16.2 via pgserver 0.1.4 - worked; no SQLite fallback needed** |
| psycopg | 3.3.10. The psycopg-binary DLL was **blocked by Windows Application Control**, so the pure-Python implementation is used with the `libpq.dll` shipped inside pgserver |
| DuckDB | 2.0.1 (Athena-style SQL) |
| SFTP | paramiko 5.1.0 + `sftpserver` 0.3 handler (package worked; real SFTP on 127.0.0.1:3373, runtime RSA host key, gitignored) |
| Playwright | 1.65.3, **worked** (headless Chromium downloaded; console + network + screenshots captured) |
| newman | 6.2.3 via `npx newman` (local devDependency) |
| pytest | 9.2.0 |

## Data volumes
| Item | Count |
|---|---|
| Employees | 2,000 (ALD 796, BRM 671, CDP 533), fixed seed 20261210 |
| Travel rows generated | 20,462 = 19,988 historical + 236 in 10 daily SFTP files + 238 in the INC-003 drill batch |
| Countries / firms | 12 / 3 |
| Seeded data-quality defects | 4 orphans, 6 overlapping trips, 3 invalid trip lengths, 2 cross-firm rows (all found by the validation SQL) |
| SFTP uploads | 13 (10 daily files + drill batch delivered 3 times): 12 processed, 1 rejected as duplicate |
| S3 objects | 24 (raw/travel 12, logs/api 11, quarantine/travel 1) |
| DynamoDB items | employees 2,000; travel 20,495 (incl. 33 records created through the API by drills/newman/UI); file registry 11 |
| CloudWatch Logs | log group `/triage-lab/api`: 11 streams, 435 events; 3 metric filters + 2 alarms defined |
| PostgreSQL replica | employees 2,000; travel_records 20,495; file_registry 11 |

## Incidents (final run)
| ID | Category | Pri | Detected via (tool) | Root cause | Fix | Validation | Automated drill time |
|---|---|---|---|---|---|---|---|
| INC-001 | Auth | P2 | CloudWatch Logs `filter_log_events` | `Bearer` compared case-sensitively | Case-insensitive scheme check | PASSED: integration 0/40 -> 40/40 OK; 40 -> 0 `AUTH_INVALID_SCHEME` | 12.2 s |
| INC-002 | Integration | P2 | newman (Travel folder) + CloudWatch | Strict ISO-only date parser | Accept DD-MM-YYYY, normalise to ISO | PASSED: partner 30x 422 -> 30x 201; newman 2/10 -> 0/10 failed | 13.2 s |
| INC-003 | Data | P1 | PostgreSQL validation SQL + Athena-style SQL (DuckDB) | Non-idempotent SFTP loader | SHA-256 registry + natural keys + safe SQL fix | PASSED: duplicates 238 -> 0; false flags 33 -> 0; re-delivery skipped | 34.2 s |
| INC-004 | UI | P3 | Playwright console + network capture | Script id `submitBtn` vs page id `submit-btn` | Correct id + id-consistency test | PASSED: TypeError 1 -> 0; 0 -> 1 POST /travel (201) | 13.6 s |
| INC-005 | Security | P1 | newman Negative Tests + CloudWatch | Report trusted `?firm=` and skipped role check | Tenant from token + firm_admin check | PASSED: cross-firm rows 7,678 -> 0; newman 5/16 -> 0/16 failed | 87.6 s |
| INC-006 | Performance | P3 | Latency test + Athena-style p95 query | Scan + filter instead of GSI Query | Query tenant-scoped GSI | PASSED: p95 5,510.9 -> 705.1 ms (7.8x) | 317.6 s |

Drill time = machine time from fault enabled to validation passed (not human resolution time).
INC-006 time is dominated by the 60 deliberately slow Scan requests.

## Key numbers
| Measure | Before | After |
|---|---|---|
| INC-003 duplicate rows detected / removed | 238 detected | 238 removed by `f01` (238 backed up) + 238 removed from DynamoDB source; 0 remain |
| INC-003 183-day flags (reported / false) | 171 / 33 false (baseline 138) | 138 / 0 false |
| INC-005 other-firm rows returned to firm ALD | 7,678 rows, 1,204 employees (4,330 rows / 671 employees via `?firm=BRM`) | 0 |
| INC-006 client latency p50 / p95 (60 req) | 4,753.3 / 5,510.9 ms | 614.2 / 705.1 ms |
| INC-006 server latency p95 (Athena-style a03) | 5,401.8 ms | 705.7 ms |
| INC-006 DynamoDB items read per request | 20,495 (Scan) | 10.3 (Query) |
| Postman / newman full collection (fixed build) | - | 18 requests in 5 folders (22 HTTP calls incl. token pre-requests), 46 assertions, **0 failed** |
| pytest | - | **47 passed**, 0 failed |

Documentation and SQL: 8 validation queries, 3 safe-fix scripts, 6 Athena-style queries (+2 reference
Athena DDL files); 6 incident records, 1 problem record (PRB-001 with known error KE-001), 6 change
records, 2 ADO-style bug work items, 6 KB articles, 5 runbooks, SLA policy, handover template + 1
sample, trend report.

## What could not be done, and why
* **Real AWS and Amazon Athena were not used** (no cloud accounts allowed). AWS is emulated by moto.
  The "Athena-style" SQL runs in DuckDB. The code targets real AWS when the endpoint override is removed,
  but that path was not executed.
* **moto ignores JSON filter patterns** (`{ $.status = 401 }` returns every event), so detection uses term
  patterns plus client-side JSON parsing. **Metric filters and alarms are stored but not evaluated** by
  moto (the alarm state stays OK), so the 401/5xx/422 counts are computed with `filter_log_events`.
* **Absolute DynamoDB latencies are emulator-bound.** moto evaluates Query by iterating items in Python
  (about 600 ms per call), so the real-AWS speed-up would differ. The items-read reduction is the
  representative figure. A run-time bimodality (about 700 ms vs about 220 ms) was observed in an earlier
  run, so p95 is the more stable number.
* **psycopg-binary was blocked by Application Control.** It was worked around with psycopg's pure-Python
  implementation and pgserver's libpq.
* **INC-001 401 events have no client_id**, because the request is rejected before the token is read.
  Attribution to the integration comes from the traffic source and the header comparison.
* `a05_duplicate_booking_refs.sql` has `LIMIT 100`, so it returned 100 of the 238 duplicated booking refs.
* The data-quality fix scripts `f02`/`f03` (orphans, invalid lengths) are verified in pytest against a
  throwaway database but were **not applied** to the lab replica. In the docs they are proposed changes.
* SLA "met" statements are based on automated drill time in a simulation, not on human handling time.

## Facts for resume (each verified in this repository)
1. Built a local Tier 1.5 support lab (FastAPI, boto3 against moto-emulated S3/DynamoDB/CloudWatch Logs, PostgreSQL 16, SFTP), and ran 6 incident drills that each detect, fix and validate a fault automatically. 6/6 validations passed.
2. Detected a duplicate SFTP batch load with PostgreSQL validation SQL (CTEs, window functions) that found 238 duplicate rows and 33 false 183-day tax-residency flags. Both went to 0 after the fix.
3. Wrote a safe production data fix (pre-check, backup table, transaction, guarded post-check, documented rollback) that removed 238 duplicates with 238 rows backed up.
4. Made an SFTP loader idempotent with a SHA-256 checksum registry and natural-key IDs. A third delivery of the same file was quarantined instead of loaded.
5. Found a cross-tenant data exposure (7,678 other-firm rows visible to one client) with Postman/newman negative tests and CloudWatch Logs. Fixed it with a token-based tenant filter and least-privilege role check, bringing exposure to 0.
6. Cut API p95 latency from 5.5 s to 0.7 s (7.8x) and items read per request from 20,495 to about 10 by replacing a DynamoDB Scan with a GSI Query, measured before and after.
7. Wrote Athena-style (Presto) SQL over S3-partitioned API logs and batch files (errors by route, 401 spikes, p95 latency, duplicate-file detection), run locally with DuckDB.
8. Wrote a Postman v2.1 collection (18 requests, 46 assertions, schema and negative tests) run headless with newman (JSON/JUnit). It caught 2 regressions on faulted builds (2/10 and 5/16 assertions failed).
9. Captured browser DevTools evidence with Playwright (console TypeError and missing network call) to root-cause a dead Submit button. Verified the fix (POST 201) with screenshots.
10. Diagnosed an auth outage (40/40 integration calls rejected with 401) with CloudWatch Logs filters, traced to a case-sensitive Bearer check (RFC 7235). Validated 40/40 succeeding after the fix.
11. Wrote ITIL-style service records: SLA policy (P1-P4, escalation path), 6 incident records, 1 problem record with known error, 6 change records, 2 Azure DevOps-style bugs, 6 KB articles, 5 runbooks and a trend report.
12. Wrote 47 pytest tests (moto in-process mocks, throwaway PostgreSQL) with at least one regression test per incident. All pass.
