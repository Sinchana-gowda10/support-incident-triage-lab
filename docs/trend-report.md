# Incident Trend Report - MobilityTrack (lab period ending 2026-12-10)

Source: the six incident drills in `evidence/` (automated drill times, synthetic data).

## Incidents by category and priority
| Category | P1 | P2 | P3 | Total |
|---|---|---|---|---|
| Access / Authentication | | 1 (INC-001) | | 1 |
| Integration | | 1 (INC-002) | | 1 |
| Data / Integration (SFTP) | 1 (INC-003) | | | 1 |
| UI / Front-end | | | 1 (INC-004) | 1 |
| Access / Security | 1 (INC-005) | | | 1 |
| Performance | | | 1 (INC-006) | 1 |
| **Total** | **2** | **2** | **2** | **6** |

## Detection source
| Detected via | Incidents |
|---|---|
| CloudWatch Logs filter | INC-001 (also supporting INC-002, INC-005) |
| Postman / newman regression run | INC-002, INC-005 |
| PostgreSQL validation SQL | INC-003 |
| Athena-style SQL over S3 | INC-003 (files), INC-006 (latency p95) |
| Browser DevTools (Playwright capture) | INC-004 |

## Automated drill time (fault enabled -> validation passed)
| Incident | Seconds |
|---|---|
| INC-001 | 12.2 |
| INC-002 | 13.2 |
| INC-003 | 34.2 |
| INC-004 | 13.6 |
| INC-005 | 87.6 |
| INC-006 | 317.6 (dominated by 60 slow Scan requests) |

## Observations
1. **5 of 6 incidents were release regressions** (INC-001, 002, 004, 005, 006) that an existing
   check would have caught before production: the Postman negative tests catch INC-001/002/005, the
   UI id test catches INC-004, and the query-path test catches INC-006.
2. **The two P1s were data-centric** (duplicate load, cross-tenant exposure). Both needed Tier 2/dev
   or a data change, so they are the main escalation drivers.
3. **Tier 1 could have routed 4 of 6 correctly at first contact** with the KB articles (error
   code -> KB mapping for 401/422, DevTools check for the UI, "same trip twice" check for duplicates).

## Process-improvement recommendations
1. **Run the newman collection and pytest as a release gate.** All five regressions have an automated
   test that fails on the faulted build (newman: INC-002 2/10 and INC-005 5/16 assertions failed;
   pytest regression tests for every incident). Blocking the deploy on these turns P1/P2 incidents
   into failed builds and removes most escalations.
2. **Post-load data-quality check with an alert.** Run `v00_data_quality_summary.sql` after every
   SFTP load + sync and alert Tier 1.5 when `duplicate_rows > 0` or `false_flags_183 > 0`. INC-003
   would have been caught before clients saw 33 false flags. Also work off the existing backlog
   (4 orphans, 6 overlaps, 3 invalid lengths, 2 cross-firm rows) with f02/f03 under a CHG.
3. **Error-code-driven Tier 1 triage.** Every API error carries a stable `error.code` and an
   `x-request-id`. Publish the code -> KB -> priority table (RB-api-401-triage, KB-001..006) to the
   service desk and require the request id on every ticket, so Tier 1 resolves expired-token and
   bad-data cases itself and routes the rest with evidence. Target: fewer than 1 in 3 auth/date
   tickets escalated to Tier 1.5.
