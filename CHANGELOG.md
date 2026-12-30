# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [3.0.0] - 2026-12-30

LLM layer with a held-out evaluation, Terraform, canary deploys with automatic rollback, and network diagnosis.
Without the new options, all v2 commands behave as before. Measured results: [REPORT_v3.md](REPORT_v3.md).

### Added
- **LLM layer** (opt-in): OpenAI-compatible client, tested with Ollama and `phi4-mini`. Triage with `--llm`, KB drafts and
  escalation summaries, top-k retrieval, a prompt token budget and token logging.
- **Guardrails:** redaction of emails and secrets, untrusted-text wrapping, prompt-injection flag, JSON-schema validation, a policy
  step in code, and a fallback to rules or templates. The output states which path was used.
- **Versioned prompts** (`prompts/`) with few-shot examples and a changelog with dev-set scores.
- **Evaluation** (`eval/`, `python -m triage_lab eval`): frozen test set of 118 tickets, a separate dev set of 47, raw outputs in
  `eval/results/`. The workflow `llm-eval.yml` runs the model on demand.
- **Terraform** (`infra/`, `infra.yml`): S3, DynamoDB with GSIs, log group, metric filters and SLO alarms on LocalStack.
- **Deploys** (`deploy.yml`): staging checks, canary, rollback drill, manual approval, GHCR tags with version and git SHA, status page.
- **`netcheck.sh`**, incident INC-007 with change record and post-incident review, and two runbooks (network, deploy rollback).
- 55 new tests, including all six v1 drills, the SFTP ingest and newman end to end.

### Changed
- A version tag starts `deploy.yml`; `release.yml` is manual and has the same approval gate.
- CI runs pytest in three shards and fails below 75% coverage. Workflow steps use `pipefail`.
- The API log records the type and message of an internal error. The response does not.
- The status page shows evaluation results and deploy / rollback events.

### Known issues
- AWS is emulated and "production" is a published image; no server runs it.
- Tickets, prompts and guardrail patterns have one author, so real tickets may score lower.
- The LLM needs seconds per ticket on a CPU; the rules need under a millisecond.
- There is no KB article for INC-007: it is an internal configuration fault that users cannot fix themselves.
- KI-007 and KI-008 from 1.1.0 are still open.

## [2.0.0] - 2026-12-28

Production-support / on-call release: CI/CD, containers, Linux on-call tooling, SLOs and alerting,
synthetic monitoring with a status page, automated ticket triage and knowledge-base generation.
The v1 incident results and records are unchanged.

### Added
- **CI/CD (GitHub Actions):** `ci.yml` runs ruff, the full pytest suite with coverage on Linux (moto,
  embedded PostgreSQL, SFTP, Playwright), shellcheck, a secret scan, newman against the API started in CI,
  and a Docker build + compose stack test. `release.yml` publishes the image to
  `ghcr.io/sinchana-gowda10/support-incident-triage-lab` on a version tag and verifies it starts healthy.
  Workflows never commit to the repository.
- **Containerised stack:** multi-stage `Dockerfile` (python:3.12-slim, non-root user, `HEALTHCHECK` on
  `/health`) and `docker-compose.yml` with api, moto, postgres and sftp, each with a healthcheck and
  `depends_on: service_healthy`. Built and run only in CI.
- **Linux on-call toolkit** (`scripts/oncall/`): `log_triage.sh` (jq + awk: top error codes, 4xx/5xx per
  route, p95 per route, request ids per error for a time window), `probe.sh` (curl synthetic checks with
  latency and exit codes), `sysinfo.sh` (processes, ports, disk, memory). All five runbooks now list the
  exact commands. `scripts/secret_scan.sh` scans tracked files and commits.
- **SLOs and alerting** (`monitoring/slo.yaml`, `python -m triage_lab slo-report`, `alerts`): availability,
  p95 latency, error rate, auth-failure rate and data freshness with error-budget burn rates; alert rules
  for 5xx spikes, 401 spikes, p95 latency and stale data, each backed by a CloudWatch metric filter and
  alarm (created in moto).
- **Synthetic monitoring** (`synthetic-monitoring.yml`, every 6 hours + manual): starts the stack, sends
  client traffic, runs the probes, SLO report and alert rules, publishes a static status page to GitHub
  Pages and opens / updates / closes an "On-call alert <date>" issue. Supports game-day fault injection.
- **Ticket triage** (`python -m triage_lab tickets ...`, SQLite): intake of the 150 feedback tickets and new
  tickets, auto-triage from the text (priority, category, matched incident/KB, owner team, SLA due times,
  first response from the KB article), lifecycle with timestamps, queue, SLA report, accuracy metrics and
  ADO-style escalation records.
- **KB generation** (`python -m triage_lab kb generate`): draft KB articles and post-incident reviews from
  the incident record, change record and request logs (deterministic templates; drafts in
  `docs/kb/drafts/`, reviews in `docs/reviews/`). Optional LLM rewrite behind a guardrail that rejects any
  number, id or error code not in the source records; skipped when no key is set.
- 64 new tests (144 in total) for the on-call scripts (exit codes via subprocess), SLO math, alert rules,
  CloudWatch alarms, the status page, ticket triage, lifecycle and SLA logic, and KB generation.
- `pyproject.toml` (ruff, pytest, coverage settings), `requirements-dev.txt`, `requirements-runtime.txt`.

### Changed
- `API_HOST`/`API_BIND` and `SFTP_HOST`/`SFTP_BIND` can be set from the environment (containers listen on
  0.0.0.0 and reach services by name). Defaults are unchanged (127.0.0.1).
- API version reported by `/docs` is 2.0.0. `requirements.txt` adds PyYAML 6.0.4.
- Import order and `datetime.UTC` modernisation from ruff's autofix in a few v1 modules (no behaviour change).
- The v1 drill request logs are kept as evidence in `evidence/v2/request_logs/` (inputs for the KB
  generator and the log-triage tests).

### Known issues
- AWS is emulated with moto: CloudWatch alarms are stored but not evaluated by moto, so the alert-rule engine
  sets their state. Real CloudWatch would evaluate the same filters and thresholds itself.
- Ticket triage accuracy is measured on the same synthetic tickets the rules were written against
  (in-sample); see REPORT_v2.md.
- KI-007 and KI-008 from 1.1.0 are still open.

## [1.1.0] - 2026-12-19

Product analyst release: what users report, what to build next, and self-service help in the app.

### Added
- **Feedback synthesis** (`triage_lab/feedback.py`): 150 synthetic user tickets and comments from three
  fictional client firms (`data/feedback/user_feedback.csv`). They are clustered with TF-IDF + KMeans into
  8 themes, each with its size, severity mix, example quotes, a weekly trend and links to related incidents
  (INC-001 to INC-006). Results: [docs/product/feedback_themes.md](docs/product/feedback_themes.md).
- **User stories and backlog** (`triage_lab/backlog.py`): 10 user stories with Given/When/Then acceptance
  criteria and RICE scores. Reach comes from the feedback theme sizes. Includes a prioritised backlog table:
  [docs/product/user_stories.md](docs/product/user_stories.md).
- **In-app help** on `/ui`: a "?" tooltip on every field, button and table column (14 in total). Tooltips
  open on hover or keyboard focus and close with Escape.
- **Help Center** at `/ui/help`: 6 how-to articles generated from the KB articles. Each shows what you see,
  why it happens and how to fix it. Internal Tier 1 routing steps are not shown.
- **Known issues** page at `/ui/known-issues`: 8 issues with status, workaround and a link to the help article.
- **Test plan** with scope, approach, environments, entry/exit criteria, risks and a traceability matrix from
  every user story and incident to its tests: [docs/test_plan.md](docs/test_plan.md).
- 33 new automated tests (80 in total): 13 for feedback synthesis, 3 for the backlog, 6 for the help routes,
  8 Playwright browser tests for tooltips and help pages, and 3 that check the traceability matrix.

### Changed
- `/ui` header now links to the Help Center and Known issues. The existing sign-in, submit and lookup flows
  are unchanged and covered by an end-to-end test.
- API version reported by `/docs` is 1.1.0.
- `requirements.txt` adds numpy 2.5.5, scipy 1.18.1, scikit-learn 1.6.1 and pandas 3.1.2.
- `.gitignore` keeps `data/feedback/` under version control (other generated data stays ignored).

### Fixed
- No new defect fixes in this release. The six incident fixes from v1.0.0 (CHG-001 to CHG-006) stay
  covered by their regression and fault-reproduction tests. They are now also listed as resolved on the
  Known issues page.

### Known issues
- **KI-007** - The web page does not renew an expired access token. After 60 minutes, actions fail with
  `Error 401: AUTH_EXPIRED`. Workaround: click **Get token** again. Reproduced by
  `test_known_issue_ki007_expired_token_reproduces`.
- **KI-008** - Days per country on the web page always shows the current report year (2026). There is no
  year selector yet. Workaround: `GET /employees/{id}/travel?year=YYYY`.
- The feedback data is synthetic. Theme sizes show the method working, not real user volumes.

## [1.0.0]

- Six incident drills (INC-001 to INC-006), each with an incident record, change record, KB article and
  regression test. Also includes a problem record (PRB-001), two development escalations, a Postman/newman
  collection, PostgreSQL validation and safe-fix SQL, Athena-style log queries and 47 pytest tests.
