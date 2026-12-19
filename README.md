# Support Incident Triage Lab

A hands-on simulation of **Tier 1.5 application support** on a small but realistic app. Six production
incidents are injected into "MobilityTrack", a fictional tracker of employees' business-travel days per
country, then **detected, triaged, root-caused, fixed, validated and documented** with ITIL-style records.
Everything runs locally on one Windows laptop with no cloud accounts. The data is synthetic.

**Results from the drills, all measured:** 6/6 incidents detected and validated by automation,
plus 47/47 pytest and 46/46 Postman assertions passing on the fixed build.

* Duplicate SFTP load: 238 duplicate rows and 33 false 183-day flags found, then removed (0 after).
* Cross-tenant exposure: 7,678 other-firm rows exposed before the fix, 0 after.
* Scan replaced by Query: p95 went from 5.5 s to 0.7 s, and items read per request from 20,495 to about 10.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        UI["Web UI /ui<br/>(HTML + vanilla JS)"]
        PM["Postman / newman"]
        INT["HR integrations<br/>(BRM, CDP)"]
        UP["Booking provider<br/>(daily CSV)"]
    end
    subgraph Local["Local laptop - no cloud accounts"]
        API["FastAPI<br/>MobilityTrack API"]
        SFTP["SFTP server<br/>127.0.0.1:3373 (paramiko)"]
        LD["Idempotent batch loader<br/>(SHA-256 registry)"]
        subgraph AWS["AWS services emulated by moto (127.0.0.1:5001)"]
            DDB[("DynamoDB<br/>employees / travel / file-registry")]
            S3[("S3 triage-lab-data<br/>raw/ logs/ quarantine/")]
            CW["CloudWatch Logs<br/>/triage-lab/api + metric filters"]
        end
        PG[("PostgreSQL 16 replica<br/>(pgserver)")]
        DUCK["DuckDB<br/>Athena-style SQL"]
    end
    UI & PM & INT -->|Bearer token| API
    API --> DDB
    API -->|JSON logs| CW
    UP -->|SFTP put| SFTP --> LD
    LD -->|raw archive| S3
    LD --> DDB
    DDB -->|sync| PG
    CW -.->|export dt= partitions| S3
    S3 --> DUCK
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
.venv\Scripts\python -m pip install -r requirements.txt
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
UI: http://127.0.0.1:8000/ui (demo client `ald-admin` / `ald-admin-demo`). API docs: http://127.0.0.1:8000/docs.

Faults are off by default. `INJECT_FAULTS=INC-001,INC-005` (or `all`) re-enables them for a build; the
drill runner does this automatically on a separate port (8100).

## Repository layout
```
triage_lab/        API, auth, faults, loader, SFTP, replica sync, Athena-style engine, drills, CLI
sql/validation/    PostgreSQL checks: duplicates, orphans, overlaps, trip length, 183-day, isolation
sql/fixes/         safe production fixes (pre-check, backup, transaction, guarded post-check, rollback)
sql/athena/        Athena-style queries + reference Athena DDL
postman/           v2.1 collection + local environment (folders: Auth, Employees, Travel, Reports, Negative Tests)
tests/             80 pytest tests incl. a regression test per incident and Playwright help-page tests
docs/product/      feedback themes, user stories and RICE backlog (v1.1.0)
docs/              SLA policy, incidents, problem, changes, escalations, KB, runbooks, handover, trend report
data/feedback/     synthetic user feedback tickets (150 rows)
evidence/          drill outputs, screenshots, newman/pytest results, metrics
```

## Skills demonstrated (Tier 1.5 application support)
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

## License
MIT - see [LICENSE](LICENSE). All companies, people and data in this project are fictional.
