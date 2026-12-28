# Support Incident Triage Lab

[![CI](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/ci.yml)
[![Release image](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/release.yml/badge.svg)](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/release.yml)
[![Synthetic monitoring](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/synthetic-monitoring.yml/badge.svg?branch=main)](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/workflows/synthetic-monitoring.yml)
[![Container](https://img.shields.io/badge/ghcr.io-support--incident--triage--lab-blue?logo=docker)](https://github.com/Sinchana-gowda10/support-incident-triage-lab/pkgs/container/support-incident-triage-lab)
[![Status page](https://img.shields.io/badge/status-page-brightgreen)](https://sinchana-gowda10.github.io/support-incident-triage-lab/)

A hands-on simulation of **production support and on-call engineering** on a small but realistic app.
Six production incidents are injected into "MobilityTrack", a fictional tracker of employees'
business-travel days per country, then **detected, triaged, root-caused, fixed, validated and documented**
with ITIL-style records. Version 2.0.0 adds the operations layer around it: **CI/CD, a containerised
stack, a Linux on-call toolkit, SLOs with alerting, synthetic monitoring with a public status page and
on-call issues, automated ticket triage and automatic knowledge-base generation**. No cloud accounts or
paid services: AWS is emulated with moto, and containers are built and run only in GitHub Actions.
The data is synthetic.

**Results from the v1 drills, all measured:** 6/6 incidents detected and validated by automation,
plus 47/47 pytest and 46/46 Postman assertions passing on the fixed build.

* Duplicate SFTP load: 238 duplicate rows and 33 false 183-day flags found, then removed (0 after).
* Cross-tenant exposure: 7,678 other-firm rows exposed before the fix, 0 after.
* Scan replaced by Query: p95 went from 5.5 s to 0.7 s, and items read per request from 20,495 to about 10.

v2.0.0 measured results are in [REPORT_v2.md](REPORT_v2.md).

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        UI["Web UI /ui<br/>(HTML + vanilla JS)"]
        PM["Postman / newman"]
        INT["HR integrations<br/>(BRM, CDP)"]
        UP["Booking provider<br/>(daily CSV)"]
    end
    subgraph Stack["Runtime: local laptop, or docker compose in GitHub Actions"]
        API["FastAPI<br/>MobilityTrack API<br/>(non-root container, HEALTHCHECK /health)"]
        SFTP["SFTP server :3373<br/>(paramiko)"]
        LD["Idempotent batch loader<br/>(SHA-256 registry)"]
        subgraph AWS["AWS services emulated by moto :5001"]
            DDB[("DynamoDB<br/>employees / travel / file-registry")]
            S3[("S3 triage-lab-data")]
            CW["CloudWatch Logs + metric filters<br/>+ alarms (401, 5xx, p95, freshness)"]
        end
        PG[("PostgreSQL 16 replica<br/>(pgserver locally, postgres:16 in compose)")]
    end
    subgraph Ops["Operations layer (v2.0.0)"]
        TK["on-call toolkit<br/>log_triage / probe / sysinfo"]
        SLO["slo-report + alert rules<br/>monitoring/slo.yaml"]
        TIX[("tickets (SQLite)<br/>auto-triage, SLA clock")]
        KB["kb generate<br/>KB drafts + PIRs"]
    end
    subgraph GH["GitHub"]
        CI["Actions: CI, release,<br/>synthetic monitoring (6 h)"]
        GHCR[("ghcr.io image")]
        PAGES["Pages status page"]
        ISS["Issues: On-call alert"]
    end
    UI & PM & INT -->|Bearer token| API
    API --> DDB
    API -->|JSON request logs| CW
    UP -->|SFTP put| SFTP --> LD
    LD --> S3
    LD --> DDB
    DDB -->|sync| PG
    API -.->|logs| TK & SLO
    DDB -.->|freshness| SLO
    SLO -->|alarm state| CW
    TIX -.->|TF-IDF match| KB
    CI --> GHCR
    CI -->|probes, SLOs, alerts| PAGES
    CI -->|alert fired / recovered| ISS
```

## Tech stack (versions pinned in `requirements.txt` / `package.json`)
Python 3.12, FastAPI 0.166, uvicorn 0.56, boto3 1.44, **moto 5.2.7 (server mode)** for S3, DynamoDB and
CloudWatch Logs, PostgreSQL 16.2 via **pgserver 0.1.4**, psycopg 3.3, DuckDB 2.0.1, paramiko 5.1 +
sftpserver 0.3, Playwright 1.65 (headless Chromium), pytest 9.2, Postman collection v2.1 run with
**newman 6.2.3**.

> **Honest note:** the AWS services are **emulated locally with moto**. The same boto3 code targets real
> AWS by removing the endpoint override: set `TRIAGE_LAB_TARGET=aws`, unset `AWS_ENDPOINT_URL`, and use
> normal credentials (see `triage_lab/config.py` and `triage_lab/aws.py`). The "Athena-style" queries are
> Presto-syntax SQL run with DuckDB over files downloaded from the emulated S3 bucket. Amazon Athena is
> not used; reference Athena DDL is in `sql/athena/ddl/`.

## Incidents

| ID | Category | Pri | Detected via | Root cause | Fix | Validation (measured) |
|---|---|---|---|---|---|---|
| [INC-001](docs/incidents/INC-001.md) | Auth | P2 | CloudWatch Logs filter | `Bearer` scheme compared case-sensitively | Case-insensitive check (RFC 7235) | Integration calls 0/40 -> 40/40 OK; 40 -> 0 `AUTH_INVALID_SCHEME` |
| [INC-002](docs/incidents/INC-002.md) | Integration | P2 | newman + CloudWatch | Strict ISO parser rejects partner DD-MM-YYYY | Normalise DD-MM-YYYY to ISO 8601 | Partner posts 30x 422 -> 30x 201; newman 2/10 -> 0/10 failed |
| [INC-003](docs/incidents/INC-003.md) | Data | P1 | PostgreSQL validation SQL + Athena-style SQL | Loader not idempotent; re-delivered file loaded twice | Checksum registry + natural keys + safe SQL fix | 238 dupes / 33 false flags -> 0 / 0; re-delivery skipped |
| [INC-004](docs/incidents/INC-004.md) | UI | P3 | Playwright console + network capture | `getElementById("submitBtn")` vs id `submit-btn` | Correct id + id-consistency test | TypeError 1 -> 0; POST /travel 201 |
| [INC-005](docs/incidents/INC-005.md) | Security | P1 | newman negative tests + CloudWatch | Report trusted `?firm=` and skipped role check | Tenant from token + firm_admin role check | Cross-firm rows 7,678 -> 0; newman 5/16 -> 0/16 failed |
| [INC-006](docs/incidents/INC-006.md) | Performance | P3 | Latency test + Athena-style p95 | DynamoDB Scan + filter instead of GSI Query | Query tenant-scoped GSI | p95 5,511 ms -> 705 ms; items read 20,495 -> 10.3 |

Each incident has a change record ([docs/changes](docs/changes)) and a client-facing KB article
([docs/kb](docs/kb)). The P1 data issue also has a problem record ([PRB-001](docs/problems/PRB-001.md)),
and two items were escalated as Azure DevOps-style bugs ([docs/escalations](docs/escalations)). Drill
times are *automated drill time* (machine time from fault enabled to validation passed). They are not
human resolution times.

## Evidence (screenshots)
| INC-004 faulted build: Submit does nothing | INC-004 fixed build: record saved |
|---|---|
| ![faulted](evidence/INC-004/ui_faulted.png) | ![fixed](evidence/INC-004/ui_fixed.png) |

Other evidence: CloudWatch filter results, newman JSON/JUnit, SQL outputs, the safe-fix transcript and
Athena-style query results are in [`evidence/`](evidence). The final metrics are in
[`evidence/report/metrics.json`](evidence/report/metrics.json) and [REPORT.md](REPORT.md).

## v2.0.0: operations layer

### CI/CD (GitHub Actions)
| Workflow | Trigger | What it does |
|---|---|---|
| [`ci.yml`](.github/workflows/ci.yml) | push, PR | ruff lint; full pytest suite with coverage on Linux (moto, embedded PostgreSQL, SFTP, Playwright); shellcheck; secret scan of tracked files and history; newman against the API started in CI; Docker build + compose stack test (healthy wait, seed, ingest, newman, smoke probe) |
| [`release.yml`](.github/workflows/release.yml) | tag `v*` | builds the image and publishes it to `ghcr.io/sinchana-gowda10/support-incident-triage-lab` with `GITHUB_TOKEN` (`packages: write`), then pulls it back and checks the container becomes healthy |
| [`synthetic-monitoring.yml`](.github/workflows/synthetic-monitoring.yml) | every 6 h + manual | starts the stack, sends client traffic, runs probes, `slo-report` and the alert rules, publishes the [status page](https://sinchana-gowda10.github.io/support-incident-triage-lab/), opens / updates / closes the **On-call alert** issue |

No workflow commits to the repository. The status page keeps its run history in `history.json` on the Pages site.

### Containerised stack
* [`Dockerfile`](Dockerfile): multi-stage (`python:3.12-slim`), dependencies in a venv in the build stage, non-root
  user `app` (uid 10001), `HEALTHCHECK` on `GET /health`.
* [`docker-compose.yml`](docker-compose.yml): `api` + `moto` (`motoserver/moto:5.2.7`) + `postgres` (`postgres:16-alpine`)
  + `sftp` (same image), each with a healthcheck; the API waits for the others with `depends_on: condition: service_healthy`.
  SFTP and the loader share the `labdata` volume.
* Docker is not used on the development laptop: images are built and run only in GitHub Actions (ubuntu-latest).

```bash
docker compose up -d --build --wait
docker compose exec -T api python -m triage_lab seed
docker compose exec -T api python -m triage_lab ingest
bash scripts/oncall/probe.sh -u http://127.0.0.1:8000
docker compose down -v
```

### Linux on-call toolkit ([`scripts/oncall/`](scripts/oncall))
All scripts use `set -euo pipefail`, pass shellcheck, print `--help`, and use documented exit codes (tested in
[`tests/test_oncall_scripts.py`](tests/test_oncall_scripts.py)). Each runbook in [docs/runbooks](docs/runbooks) has a
"Linux on-call toolkit" section with the exact commands for that situation.

| Script | Does | Exit codes |
|---|---|---|
| `log_triage.sh [-d DIR] [--since/--until TS \| --last MIN] [--route PREFIX]` | Summarises the JSON request logs with jq + awk: totals, top error codes, 4xx/5xx per route, p50/p95/max latency per route, most recent request ids per error code | 0 ok, 1 5xx present, 2 usage, 3 no logs / no parser, 4 empty window |
| `probe.sh [-u URL] [--max-latency-ms N]` | Synthetic checks with curl: `/health`, `POST /auth/token`, `GET /employees/{id}/travel` with the integrations' lower-case `bearer` scheme; latency + HTTP code per check | 0 all pass, 1 a check failed, 2 usage, 3 no curl |
| `sysinfo.sh [--ports name:port,...]` | Service processes, listening ports, disk use, memory | 0 ok, 1 port closed or threshold breached, 2 usage |

### SLOs and alerting ([`monitoring/slo.yaml`](monitoring/slo.yaml))
| SLO | Objective (60-min window) |
|---|---|
| availability | >= 99.5% of requests not 5xx |
| latency_p95 | >= 95% of requests within 1000 ms (p95 <= 1000 ms) |
| error_rate | >= 98% of requests without 422 / 5xx |
| auth_failure_rate | >= 99% of requests without 401 |
| data_freshness | newest successful SFTP load <= 26 h old |

| Alert rule | Fires when | CloudWatch alarm (moto) |
|---|---|---|
| api-5xx-spike | >= 5 responses 5xx in 5 min | `triage-lab-Api5xxCount-high` |
| api-401-spike | >= 20 responses 401 in 5 min | `triage-lab-Api401Count-high` |
| api-p95-latency-high | p95 of `/employees` routes > 1500 ms (>= 20 requests in 5 min) | `triage-lab-ApiLatencyP95-high` |
| data-stale | newest successful load > 26 h old, or none | `triage-lab-DataFreshnessHours-high` |

```bash
python -m triage_lab slo-report --logs logs            # SLI, error-budget burn rate, PASS/FAIL per SLO
python -m triage_lab alerts --logs logs --cloudwatch   # evaluate rules, create filters/alarms, set alarm states
```
moto stores alarms but does not evaluate them, so the rule engine evaluates the same thresholds and writes the
alarm state back (`set_alarm_state`) with the evidence in the state reason.

### Status page and game day
[Status page](https://sinchana-gowda10.github.io/support-incident-triage-lab/): uptime per synthetic check, the SLO
table, recent alerts and run history, rebuilt by every monitoring run. Game day: the monitoring workflow was run
with `INC-001` (401s) and `INC-006` (latency) injected; each fault fired its alert, opened an **On-call alert**
issue with the diagnosis attached, and the next healthy run closed it with a resolution comment. Timings are in
[REPORT_v2.md](REPORT_v2.md).

### Ticket triage (`python -m triage_lab tickets ...`)
SQLite ticket store ([`triage_lab/tickets/`](triage_lab/tickets)) with a lifecycle state machine
`NEW -> TRIAGED -> IN_PROGRESS -> RESOLVED | ESCALATED`, timestamps and an event history.
Auto-triage reads **only the ticket text** and sets priority (P1-P4 from [docs/sla-policy.md](docs/sla-policy.md)),
category, the matched incident / KB article (TF-IDF + cosine similarity, same setup as the feedback analysis),
owner team, SLA due times (P1 24x7; P2-P4 business hours 08:00-20:00 IST, Mon-Fri) and a first response built from the
KB article's customer-facing sections.

```bash
python -m triage_lab tickets ingest            # 150 feedback tickets, auto-triaged
python -m triage_lab tickets new --firm "Aldervale Consulting" --text "Our report shows another firm's employees"
python -m triage_lab tickets queue             # open tickets by priority and due time
python -m triage_lab tickets escalate FB-0003  # ESCALATED + ADO-style record (format of docs/escalations/)
python -m triage_lab tickets sla-report
python -m triage_lab tickets metrics           # accuracy vs the generator's hidden labels
```

### Knowledge-base generation (`python -m triage_lab kb generate INC-00N | --all`)
Builds a draft KB article (symptom, cause in plain language, resolution, Tier 1 first-contact steps) and a
post-incident review from the incident record, the change record and the request logs, with deterministic
templates. Drafts ([docs/kb/drafts](docs/kb/drafts)) pass the Help Center parser and its route tests; reviews are
in [docs/reviews](docs/reviews). An optional LLM rewrite runs only when `LLM_API_KEY` and `LLM_API_URL` are set
(any OpenAI-compatible endpoint) and is rejected if it adds any number, record id or error code that is not in
the source records. No key is configured in this repository, so the published drafts are template output.

## Product analyst artifacts (v1.1.0)
| Artifact | What it shows |
|---|---|
| [Feedback themes](docs/product/feedback_themes.md) | 150 synthetic user tickets clustered (TF-IDF + KMeans) into 8 themes with sizes, quotes, weekly trend and links to incidents |
| [User stories and backlog](docs/product/user_stories.md) | 10 user stories with Given/When/Then acceptance criteria, RICE scores and a prioritised backlog |
| [Test plan](docs/test_plan.md) | Scope, approach, environments, entry/exit criteria, risks and a traceability matrix from stories and incidents to tests |
| In-app help | "?" tooltips on every field and action at `/ui`, a Help Center at `/ui/help` and a Known issues page at `/ui/known-issues` |
| [Changelog](CHANGELOG.md) | v1.1.0 release notes: features, fixes and known issues |

Regenerate: `.venv\Scripts\python -m triage_lab.feedback` then `.venv\Scripts\python -m triage_lab.backlog`.

## How to run (Windows PowerShell)
```powershell
git clone https://github.com/Sinchana-gowda10/support-incident-triage-lab
cd support-incident-triage-lab
python -m venv .venv
$env:PYTHONUTF8 = "1"
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm install                                     # newman (local devDependency)
.venv\Scripts\python -m playwright install chromium   # optional, for the INC-004 browser drill

# everything end to end (about 15 minutes):
powershell -ExecutionPolicy Bypass -File scripts\run_all.ps1

# or step by step:
.venv\Scripts\python -m triage_lab check-env
.venv\Scripts\python -m triage_lab start-services   # moto :5001, PostgreSQL, SFTP :3373, API :8000
.venv\Scripts\python -m triage_lab seed             # 2,000 employees, ~20k trips (fixed seed)
.venv\Scripts\python -m triage_lab ingest           # SFTP -> S3 raw -> DynamoDB -> PostgreSQL
.venv\Scripts\python -m triage_lab drill --incident INC-003   # or --all
npx newman run postman/MobilityTrack.postman_collection.json -e postman/MobilityTrack.local.postman_environment.json -r cli,json,junit
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m triage_lab report
.venv\Scripts\python -m triage_lab stop-services
```
The on-call scripts run in Git Bash on Windows (`bash scripts/oncall/probe.sh`); without jq, `log_triage.sh`
uses Python for the JSON-to-TSV step.

## How to run (Linux)
```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements-dev.txt && npm ci
python -m playwright install --with-deps chromium
python -m triage_lab start-services && python -m triage_lab seed && python -m triage_lab ingest
scripts/oncall/probe.sh && scripts/oncall/log_triage.sh --last 30 && scripts/oncall/sysinfo.sh --ports api:8000,moto:5001,sftp:3373
python -m triage_lab slo-report && python -m triage_lab alerts --cloudwatch
python -m pytest -q --cov=triage_lab
python -m triage_lab stop-services
```
Or the containerised stack with Docker Compose (see above). This is exactly what CI runs.

UI: http://127.0.0.1:8000/ui (demo client `ald-admin` / `ald-admin-demo`). API docs: http://127.0.0.1:8000/docs.

Faults are off by default. `INJECT_FAULTS=INC-001,INC-005` (or `all`) re-enables them for a build; the
drill runner does this automatically on a separate port (8100), and the monitoring workflow takes it as an input.

## Repository layout
```
triage_lab/        API, auth, faults, loader, SFTP, replica sync, Athena-style engine, drills, CLI
triage_lab/monitoring.py, status_page.py   SLIs/SLOs, alert rules, CloudWatch alarms, status page (v2)
triage_lab/tickets/  ticket store, auto-triage, SLA clock, escalation records (v2)
triage_lab/kbgen.py, llm.py   KB draft + post-incident review generation, optional guarded LLM rewrite (v2)
monitoring/        slo.yaml: SLO definitions and alert rules (v2)
scripts/oncall/    log_triage.sh, probe.sh, sysinfo.sh (v2); scripts/secret_scan.sh
.github/workflows/ ci.yml, release.yml, synthetic-monitoring.yml (v2)
Dockerfile, docker-compose.yml   container image and stack (v2, built in CI only)
sql/validation/    PostgreSQL checks: duplicates, orphans, overlaps, trip length, 183-day, isolation
sql/fixes/         safe production fixes (pre-check, backup, transaction, guarded post-check, rollback)
sql/athena/        Athena-style queries + reference Athena DDL
postman/           v2.1 collection + local environment (folders: Auth, Employees, Travel, Reports, Negative Tests)
tests/             144 pytest tests: a regression test per incident, Playwright help-page tests, v2 ops tests
docs/product/      feedback themes, user stories and RICE backlog (v1.1.0)
docs/              SLA policy, incidents, problem, changes, escalations, KB (+ drafts/), reviews/, runbooks, handover
data/feedback/     synthetic user feedback tickets (150 rows)
evidence/          drill outputs, screenshots, newman/pytest results, metrics
```

## Skills demonstrated (production support / system development engineering)
| Role requirement | Where it shows |
|---|---|
| Incident triage and prioritisation (ITIL) | SLA matrix P1-P4, six incident records with impact, triage steps and status history |
| Log analysis | CloudWatch Logs filters on structured JSON logs (request_id, error_code); Athena-style SQL over S3 log partitions |
| SQL for investigation and data fixes | Validation queries with CTEs, window functions and joins; safe-fix pattern with backup and rollback |
| API testing | Postman collection with schema checks and negative tests, run headless with newman (JSON and JUnit) |
| AWS services | boto3 against S3, DynamoDB (GSI Query vs Scan) and CloudWatch Logs (metric filters, alarms) |
| File-transfer support | Real SFTP endpoint, re-delivery handling, checksum registry, quarantine |
| Browser troubleshooting | DevTools console and network evidence captured with Playwright |
| Root cause and problem management | 5-whys in PRB-001, known-error entry, preventive actions |
| Change management | Six change records with risk, rollback and measured validation |
| Escalation to development | Azure DevOps-style bugs with repro steps, expected vs actual and business impact |
| Knowledge management | Client-friendly KB articles with Tier 1 first-contact resolution steps |
| Continuous improvement | Trend report with three recommendations to reduce escalations |
| CI/CD | GitHub Actions: lint, tests with coverage, shellcheck, secret scan, newman, container build, GHCR release |
| Containers | Multi-stage non-root image with HEALTHCHECK; four-service compose stack with healthchecks and depends_on |
| Linux on-call tooling | Bash + jq + awk + curl scripts with exit codes, used in every runbook |
| Monitoring and SLOs | SLIs, error budgets, burn rate, alert rules mapped to CloudWatch alarms, synthetic probes, status page |
| On-call practice | Game day: fault -> alert -> issue -> diagnosis -> fix -> recovery -> closed issue, with timings |
| Support automation | Ticket auto-triage with SLA clock and escalation records; KB and post-incident review generation |

## License
MIT - see [LICENSE](LICENSE). All companies, people and data in this project are fictional.
