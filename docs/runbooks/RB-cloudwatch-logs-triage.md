# RB-cloudwatch-logs-triage - Finding the failing requests in CloudWatch Logs

Log group: `/triage-lab/api` (retention 30 days). One stream per API process:
`YYYY-MM-DD/<instance>/<host>-<pid>`. Every request writes one JSON line:

```json
{"ts":"2026-12-10T11:52:03.120Z","level":"WARN","request_id":"9f1c...","method":"GET",
 "route":"/employees/{employee_id}","status":401,"latency_ms":3.1,"firm_id":null,
 "client_id":null,"error_code":"AUTH_INVALID_SCHEME","instance":"main","faults":[]}
```

## 1. Start from what the client gives you
* `x-request-id` response header -> search that id directly (exact match, fastest).
* Time window + client/firm -> filter by `error_code` or `client_id` terms.

## 2. Filter patterns
| Goal | Pattern (moto + AWS) | Real AWS JSON pattern |
|---|---|---|
| Auth failures | `"AUTH_INVALID_SCHEME"` / `"AUTH_EXPIRED"` | `{ $.status = 401 }` |
| Date format rejects | `"VALIDATION_DATE_FORMAT"` | `{ $.error_code = "VALIDATION_DATE_FORMAT" }` |
| One request | `"9f1c2a..."` | `{ $.request_id = "9f1c2a..." }` |
| Server errors | `"INTERNAL_ERROR"` | `{ $.status >= 500 }` |
| Cross-firm rows in a report | `"/reports/days-in-country"` then check `cross_firm_rows` | `{ $.cross_firm_rows > 0 }` |

**moto limitation:** moto evaluates term patterns but ignores JSON patterns (it returns every event).
The lab therefore filters with a term pattern and refines by parsing the JSON in Python
(`drill.cloudwatch_events`). On real CloudWatch the JSON patterns above work as written.

```python
logs.filter_log_events(logGroupName="/triage-lab/api", filterPattern='"AUTH_INVALID_SCHEME"',
                       startTime=start_ms)
```

## 3. Metric filters and alarms
Created by `infra.bootstrap()`: `api-401-count`, `api-5xx-count`, `api-422-count` metric filters and
alarms `triage-lab-Api401Count-high` (>20 in 5 min) and `triage-lab-Api5xxCount-high` (>5 in 5 min).
moto stores these definitions but does not evaluate them, so the lab computes the counts with
`filter_log_events`. On real AWS the alarm would page Tier 1.5.

## 4. Read the result
* Group by `client_id` and `route`: one client = integration/config issue; everyone = release issue.
* Compare `instance` (build) before/after a deploy.
* `latency_ms` + `ddb_op`/`ddb_scanned` on the travel route show a Scan regression (INC-006).

## 5. Record evidence
Save the pattern, time window, match count and 3-5 sample events to the ticket
(see `evidence/INC-00X/cloudwatch_*.json`).

## Linux on-call toolkit (v2.0.0)

Run from the repository root on the on-call host (Linux, or Git Bash on Windows). Exit codes are listed in each script's `--help`.

```bash
# Same JSON lines as CloudWatch, read locally (jq + awk; python fallback when jq is missing)
scripts/oncall/log_triage.sh -d logs --since 2026-12-10T12:00:00Z --until 2026-12-10T12:30:00Z
scripts/oncall/log_triage.sh -d logs --last 15 --top 10    # exit 1 = 5xx present in the window

# One request by id (from the client's x-request-id header)
grep -h '"request_id":"a692ced7d56a4136"' logs/api_*.jsonl | jq .

# Error codes per route with jq only
jq -r 'select(.status >= 400) | [.route, .status, .error_code] | @tsv' logs/api_*.jsonl | sort | uniq -c | sort -rn

# Alert rules + CloudWatch alarm states (metric filters api-401-count, api-5xx-count, api-latency-ms)
python -m triage_lab alerts --logs logs --cloudwatch
aws --endpoint-url http://127.0.0.1:5001 cloudwatch describe-alarms --state-value ALARM \
    --query 'MetricAlarms[].[AlarmName,StateReason]' --output text    # needs the AWS CLI; moto keys "testing"
```

`log_triage.sh` sections map to the questions in step 4: totals, top error codes, 4xx/5xx per route,
p95 per route (nearest rank, same method as `slo-report`), most recent request ids per error code.
