# RB-api-401-triage - Clients get 401 Unauthorized

Use when: a client or integration reports "access denied", "401", or "token not accepted".
Related: INC-001, KB-001, RB-cloudwatch-logs-triage.

## 1. Classify (2 min)
* One user or everyone? One firm or all firms? Started after a deploy?
* Many users / an integration down -> P2. One user -> P3.

## 2. Read the error code (the API always returns one)
| `error.code` | Meaning | Usual fix |
|---|---|---|
| `AUTH_MISSING` | No Authorization header | Client config: header not sent |
| `AUTH_INVALID_SCHEME` | Header not `Bearer <token>` | If client sends `bearer` (lowercase) this is **our** defect (RFC 7235: scheme is case-insensitive) -> INC-001 |
| `AUTH_INVALID_TOKEN` | Signature/format bad | Token copied wrong or truncated; re-issue |
| `AUTH_EXPIRED` | Token past `exp` | Client must refresh token (TTL 3600 s) |
| `AUTH_INVALID_CLIENT` | Wrong client_id/secret on /auth/token | Verify credentials, rotate if leaked |

## 3. Find the failing requests
CloudWatch Logs, log group `/triage-lab/api`:
```
filter pattern:  "AUTH_INVALID_SCHEME"            (term pattern - works in moto and AWS)
real AWS only:   { $.status = 401 && $.client_id = "brm-hr-integration" }
```
Lab helper (Python): `drill.cloudwatch_events('"AUTH_INVALID_SCHEME"', instance, start_ms)`.
Athena-style trend: `sql/athena/a02_401_spike_by_minute.sql` (401s per minute per client; a step
change right after a deploy points to a release, not the client).

## 4. Reproduce with Postman / curl
```
curl -i -H "Authorization: bearer <token>" http://127.0.0.1:8000/employees/E00003
curl -i -H "Authorization: Bearer <token>" http://127.0.0.1:8000/employees/E00003
```
If only the lowercase one fails -> server-side scheme check is case-sensitive (INC-001).
Postman: folder **Auth** -> "Lowercase bearer scheme accepted (INC-001 regression)".

## 5. Workaround / fix
* Workaround: client sends `Bearer` (capital B) - only if they can change config quickly.
* Fix: roll back / deploy the build with the case-insensitive check (CHG-001). Validate:
  zero `AUTH_INVALID_SCHEME` for the integration client in CloudWatch after the deploy and the
  Postman Auth folder green.

## 6. Close
Update the ticket with counts before/after, the CloudWatch query used, and link CHG-001.

## Linux on-call toolkit (v2.0.0)

Run from the repository root on the on-call host (Linux, or Git Bash on Windows). Exit codes are listed in each script's `--help`.

```bash
# 1. Is the API up, does a token work, does a read with the integration's lower-case `bearer` scheme work?
scripts/oncall/probe.sh -u http://127.0.0.1:8000            # exit 1 + check=read_travel http=401 -> step 2
scripts/oncall/probe.sh -u http://127.0.0.1:8000 --scheme Bearer   # passes with capital B -> scheme defect (INC-001)

# 2. How many 401s, which error codes, which routes, which request ids (last 30 minutes)
scripts/oncall/log_triage.sh -d logs --last 30
scripts/oncall/log_triage.sh -d logs --last 30 --route /employees   # narrow to the integration's routes

# 3. Does the alert rule agree? (api-401-spike: >= 20 x 401 in 5 min; also sets the CloudWatch alarm in moto)
python -m triage_lab alerts --logs logs --cloudwatch
python -m triage_lab slo-report --logs logs                          # auth_failure_rate SLO and burn rate

# 4. Containerised stack: the same commands against the published port
docker compose exec -T api python -m triage_lab alerts --logs logs
```

Read the `== top error codes` block first: `AUTH_INVALID_SCHEME` -> step 5 (scheme defect),
`AUTH_EXPIRED` -> client token handling, `AUTH_INVALID_CLIENT` -> credentials (never ask for the secret).
