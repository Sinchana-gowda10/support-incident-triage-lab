# PIR-INC-007 - Post-incident review: Travel data returns 500 after a deploy with the old AWS endpoint name

_Written from the incident record, CHG-007 and the drill evidence. Blameless format._

| Field | Value |
|---|---|
| Priority | P1 - Critical |
| Category | Network / Configuration (DNS) |
| Detected via | Synthetic probe (`probe.sh`, travel check) |
| Status | Resolved - Closed |
| Automated drill time | 29 s (fault enabled -> validation passed; machine time, not human resolution time) |
| Change | CHG-007 |

## Summary
A deploy pointed the API at `moto-aws`, a hostname that does not exist on the Compose network.

## Customer impact
No travel data could be read. Sign-in and the health endpoint kept working.

## Timeline
| Step | Time (UTC) | Since fault |
|---|---|---:|
| Fault enabled | 2026-12-30T05:36:22Z | 0 s |
| Detected by the probe | 2026-12-30T05:36:29Z | 7 s |
| Diagnosed with netcheck | 2026-12-30T05:36:43Z | 21 s |
| Fix started | 2026-12-30T05:36:43Z | 21 s |
| Validated | 2026-12-30T05:36:51Z | 29 s |

## Detection
The synthetic probe found it on the first check. The container health checks did not: `/health` does not touch AWS,
so all five containers were `healthy` during the outage.

## Request-log evidence
| Build | Requests | Errors | Cause in the server log |
|---|---:|---|---|
| faulted | 4 | 1x 500 INTERNAL_ERROR on `/employees/{employee_id}/travel` | `EndpointConnectionError: Could not connect to the endpoint URL: "http://moto-aws:5001/"` |

Source: `evidence/INC-007/log_triage_faulted.txt`, `evidence/INC-007/request_log_errors.txt`.

## Root cause
`AWS_ENDPOINT_URL` held a hostname that is not a Compose service, so the name lookup failed for every AWS call.

## Resolution
The hostname was corrected to `moto` and the API redeployed (CHG-007).

## What went well
- The probe checks a real data route, not only `/health`.
- netcheck separated "a service is down" from "one client uses the wrong name" in one run.

## What to improve
- A first run of this drill (run 52685801483) showed only `INTERNAL_ERROR` in the request log. The server log now
  records the cause.
- `/health` does not report a lost dependency.

## Action items
- [x] Log the cause of internal errors on the server side (`triage_lab/api.py`).
- [x] Test that every hostname given to the API is a Compose service (`tests/test_infra.py`).
- [x] Add the check to a runbook ([RB-network-connectivity](../runbooks/RB-network-connectivity.md)).
- [ ] Consider a separate readiness endpoint that checks DynamoDB and S3.
