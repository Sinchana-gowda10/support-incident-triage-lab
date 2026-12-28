# REPORT v2.0.0 - Production support and on-call operations

Every number here was measured on 2026-12-28 from test output, GitHub Actions logs and artifacts, the GitHub API,
or the commands named next to it. Local runs were on a Windows 11 laptop; CI, containers and monitoring ran on
GitHub-hosted `ubuntu-latest` runners. The v1 incident results (REPORT.md, REPORT_v1_1.md) are unchanged.

## 1. Tests and coverage

| | Before (v1.1.0, `e9a1f77`) | After (v2.0.0) |
|---|---|---|
| pytest, local Windows | 80 passed | 144 passed (64 new) |
| pytest, CI Linux (run 52301574652) | not run in CI (no CI existed) | 144 passed in 31.2 s, 0 failed, 0 skipped |
| Line coverage of `triage_lab` | 42% (1,933 statements, measured locally on `e9a1f77`) | 60.3% (1,709 / 2,836 statements, CI) |
| Coverage of the v2 modules | - | 92.9% (896 / 964): monitoring 97%, status_page 99%, tickets/store 97%, tickets/triage 99%, tickets/sla 98%, tickets/escalation 100%, kbgen 96%, llm 91%, cli_v2 76% |

The v1 modules that only run as long-lived processes or drills (`drill.py`, `services.py`, `pipeline.py`,
`sftp_*.py`, `traffic.py`, `report.py`) stay at 0% line coverage; they are exercised end to end by the CI
`api-newman` and `container-stack` jobs, not by pytest.

New tests: on-call scripts run through Bash with `subprocess` (11), SLO math / alert rules / CloudWatch alarms (15),
status page (4), ticket triage, lifecycle and SLA (19), KB generation and LLM guardrail (15).

## 2. CI/CD

| Workflow run | Commit | Result |
|---|---|---|
| CI [52298313914](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52298313914) | `50b5bba` (first push of the v2 series) | success, 4/4 jobs |
| CI [52301574652](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52301574652) | `49203e3` (tagged v2.0.0) | success, 4/4 jobs: lint + shellcheck + secret scan; pytest + coverage; API + newman + on-call toolkit; Docker image + compose stack |
| Release image [52303085596](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52303085596) | tag `v2.0.0` | success: built, pushed to GHCR, pulled back by digest, container reached `healthy` |

CI was iterated on a temporary branch `ci-dev` (deleted afterwards). One failure was found and fixed there:
in the container, `seed` failed with `PermissionError: /app/logs` because the non-root user could not recreate
the log directory; `/app` is now owned by the app user while the code under it stays root-owned.

**newman in CI** (collection `MobilityTrack.postman_collection.json`, run 52301574652):

| Target | Requests | Assertions | Failed |
|---|---:|---:|---:|
| API started on the runner (`start-services` + seed + ingest) | 22 | 46 | 0 |
| Containerised API (compose stack, `--env-var baseUrl=http://127.0.0.1:8000`) | 22 | 46 | 0 |

## 3. Container image and compose stack

| Fact | Value |
|---|---|
| Image | `ghcr.io/sinchana-gowda10/support-incident-triage-lab` (tags `2.0.0`, `2.0`, `latest`, `sha-49203e3`) |
| Digest | `sha256:dbcbb1e3aa9531dba232ef20f34e77ee171624d460b87e982d5a93e387f2f177` |
| Size | 85.7 MB (`docker image inspect`, 85,760,101 bytes); registry manifest: 11 layers, 85,747,308 bytes |
| Base / user | `python:3.12-slim`, multi-stage; runs as `uid=10001(app)` (checked with `docker compose exec api id`) |
| HEALTHCHECK | `GET /health` every 5 s |
| Visibility | public: anonymous token + manifest GET for `:2.0.0` returned HTTP 200, package page returns 200 without login |
| Build time in CI | 25.2 s (run 52301574652) |
| Compose stack startup (`docker compose up -d --wait`, 4 services to healthy) | 20.2 s in CI run 52301574652; 19.4 s in run 52298313914; 18.9-25.4 s across the 5 monitoring runs |
| Health results | api, moto, postgres, sftp: all `running healthy` |
| In-stack checks | seed + ingest inside the API container, newman 46/46 assertions, smoke `probe.sh`: all checks passed |

## 4. SLOs, alert rules and monitoring

SLO definitions (`monitoring/slo.yaml`, 60-minute window, `/health` excluded):

| SLO | Objective |
|---|---|
| availability | >= 99.5% of requests not 5xx |
| latency_p95 | >= 95% of requests within 1000 ms |
| error_rate | >= 98% of requests without 422 / 5xx |
| auth_failure_rate | >= 99% of requests without 401 |
| data_freshness | newest successful SFTP load <= 26 h old |

Alert rules, each with a CloudWatch metric filter and alarm created in moto:

| Rule | Threshold | Alarm |
|---|---|---|
| api-5xx-spike | >= 5 x 5xx in 5 min | triage-lab-Api5xxCount-high |
| api-401-spike | >= 20 x 401 in 5 min | triage-lab-Api401Count-high |
| api-p95-latency-high | p95 of `/employees` routes > 1500 ms, >= 20 requests in 5 min | triage-lab-ApiLatencyP95-high |
| data-stale | newest load > 26 h old, or none | triage-lab-DataFreshnessHours-high |

SLO results per monitoring run (container stack, 95 requests in window each run):

| Run | Fault | availability | latency_p95 (SLI) | error_rate | auth_failure_rate (SLI) | data_freshness | Alerts |
|---|---|---|---|---|---|---|---|
| 52298780432 | none | PASS | PASS | PASS | PASS | PASS | none |
| 52299264303 | INC-001 | PASS | PASS | PASS | FAIL | PASS | api-401-spike (31) |
| 52299771111 | none | PASS | PASS | PASS | PASS | PASS | none |
| 52300333229 | INC-006 | PASS | FAIL | PASS | PASS | PASS | api-p95-latency-high (p95 2,849 ms) |
| 52301037959 | none | PASS | PASS | PASS | PASS | PASS | none |

Healthy runs on `main`: `/employees` p95 between 208 and 249 ms. In the CI `api-newman` job the `error_rate` and
`auth_failure_rate` SLOs fail on purpose: the Postman Negative Tests folder sends invalid tokens and bad dates.

## 5. Game day (synthetic-monitoring workflow on `main`)

Fault enabled = the workflow starts deploying the faulted build (`docker compose up`). Detection = the alert
evaluation that fired. The fix = redeploying without the fault (the CHG-001 / CHG-006 code path), dispatched by
hand after the diagnosis comment.

| Step | INC-001 (401, lower-case `bearer` rejected) | INC-006 (latency, Scan instead of Query) |
|---|---|---|
| Faulted run | [52299264303](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52299264303) | [52300333229](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52300333229) |
| Fault enabled | 12:55:40Z | 13:02:07Z |
| Alert fired | 12:56:33Z, `api-401-spike` 31 x 401 (`AUTH_INVALID_SCHEME`); alarm `triage-lab-Api401Count-high` = ALARM; probe `read_travel` HTTP 401 | 13:04:24Z, `api-p95-latency-high` p95 2,849 ms; alarm `triage-lab-ApiLatencyP95-high` = ALARM; probe `read_travel` 2,418 ms |
| **Time to detect** | **53 s** | **137 s** |
| Issue opened | [#1](https://github.com/Sinchana-gowda10/support-incident-triage-lab/issues/1) at 12:56:40Z (**60 s** after fault) | [#2](https://github.com/Sinchana-gowda10/support-incident-triage-lab/issues/2) at 13:04:28Z (**141 s** after fault) |
| Diagnosis (issue comment) | `log_triage.sh`: 31 x `AUTH_INVALID_SCHEME` on `/employees` routes, portal `Bearer` calls OK -> known error INC-001 | `log_triage.sh`: travel route p95 3,216 ms, other routes 9 ms; request logs `ddb_op=Scan` on 31/31, about 20,224 items read per request -> known error INC-006 |
| Fix dispatched | 12:57:51Z | 13:05:30Z |
| Recovered (all clear) | 13:00:14Z, run 52299771111: no alert, 3/3 probes, 5/5 SLOs | 13:07:19Z, run 52301037959: no alert, p95 208 ms, `ddb_op=Query` on 31/31, about 10 items per request |
| **Time to recover** (fix dispatched -> all clear) | **143 s** (66 s from the fixed deploy starting) | **109 s** (58 s from the fixed deploy starting) |
| Issue closed with resolution comment | 13:00:19Z by the recovery run (open **3 min 39 s**) | 13:07:26Z by the recovery run (open **2 min 58 s**) |

Time to detect includes stack startup (19-20 s), seed + ingest and the traffic itself; INC-006 traffic is slow by
nature (30 lookups at about 2.5 s each).

## 6. Status page

* URL: https://sinchana-gowda10.github.io/support-incident-triage-lab/ (Pages, deployed by the monitoring workflow).
* Playwright check (Chromium, headless): **HTTP 200, 0 JS errors** (console errors + page errors), banner
  "All systems operational", 5 runs in history, 2 alerts listed. Screenshot: `evidence/v2/status_page.png`.
* Uptime per check over the 5 recorded runs: health 100% (5/5), auth_token 100% (5/5), read_travel 60% (3/5).

## 7. On-call toolkit

* `scripts/oncall/log_triage.sh`, `probe.sh`, `sysinfo.sh` and `scripts/secret_scan.sh`: shellcheck 0 findings
  (CI and locally), all use `set -euo pipefail`; exit codes covered by 11 subprocess tests.
* `log_triage.sh` and `slo-report` both use nearest-rank percentiles; on the v1 INC-006 logs both give
  p95 5,406.21 ms for `/employees/{employee_id}/travel` (asserted in a test).
* All 5 runbooks in `docs/runbooks/` now have a "Linux on-call toolkit" section with the exact commands.

## 8. Ticket triage

Run: `tickets ingest`, `tickets metrics`, escalation of every ticket auto-classified as data exposure, `tickets
sla-report` (evidence in `evidence/v2/tickets/`). Classification uses the ticket text only.

| Metric | Value |
|---|---|
| Tickets processed | 150 (all auto-triaged; 0 skipped) |
| Category accuracy vs the generator's hidden labels | 96.7% (145/150); all 5 misses are "slow" tickets left as "other" |
| Priority accuracy (P1-P4 per sla-policy) | 100% (150/150) |
| Auto-matched to a KB article | 67.3% (101/150); precision of the match 100% (101/101 point to the right incident) |
| Recall on incident-related tickets | 95.3% (101/106) |
| Auto-acknowledged at triage (KB-matched or how-to) | 119 |
| SLA status at 12:52:40Z (just after intake) | acknowledgement met 119, pending 31 (P4 feature requests and unmatched P3 waiting for an analyst); resolution within target 150, breached 0 |
| Escalations | 13 (all P1 data-exposure tickets, to the Security / Privacy officer + Tier 2 API team), ADO-style records written; sample `evidence/v2/tickets/ADO-FB-0003.md` |

Caveat: accuracy is in-sample. The keyword rules and the 0.05 similarity floor were set while looking at these 150
synthetic tickets. Tickets enter the queue at intake time (backlog import); the original report date is kept.

## 9. KB generation

| Metric | Value |
|---|---|
| Drafts generated | 6 KB drafts (`docs/kb/drafts/`) + 6 post-incident reviews (`docs/reviews/`) for INC-001..006 |
| Help Center contract | all 6 drafts parse with `help_center.parse_kb` and pass the Help Center route checks (public sections only, no Tier 1 / runbook text) |
| Section coverage vs the hand-written articles | 100%: 24/24 sections (4/4 per article) |
| Content similarity per section (TF-IDF cosine, mean over 6 articles) | 0.237 (range 0.160-0.437) |
| Key facts of the hand-written articles present in the drafts (ids, error codes, HTTP codes) | 82.1% (23/28) |
| Deterministic | regenerating gives byte-identical drafts (test) |
| **LLM path ran** | **No.** `LLM_API_KEY` / `LLM_API_URL` are not set; the call was skipped cleanly. The guardrail is covered by tests with a mocked endpoint only. |

## 10. Release, history and checks

| Check | Result |
|---|---|
| Release | https://github.com/Sinchana-gowda10/support-incident-triage-lab/releases/tag/v2.0.0 (notes from CHANGELOG [2.0.0]); tag `v2.0.0` on `49203e3` |
| Commits | 10 v2 commits on `main` (9 up to the tag + this report); 36 commits in total |
| Contributors API | `[Sinchana-gowda10]` only |
| Commit authors / committers | every commit: `Sinchana H M <sinchanagowda2016@gmail.com>` |
| Attribution check | 0 matches for AI-attribution markers (co-author trailers, AI assistant or vendor names, tool-attribution phrases) in commit messages, author fields, the tag message and the release notes; in tracked files the only matches are the required ignore entry in `.gitignore` and the two v1 reports describing this same check |
| Secret scan | `scripts/secret_scan.sh --all-history` in CI and before every push: 0 findings (225 tracked files, full history). Allow-listed: `password=config.SFTP_PASSWORD` (local demo SFTP password variable) and backticked pattern names in docs |
| Git identity | repository-local `user.name` / `user.email` only; global git config unchanged and its address appears nowhere in the repository or its history (0 matches) |
| Workflows | no workflow commits to the repository (permissions: `contents: read`) |

## Facts for resume

- Built GitHub Actions CI/CD for a FastAPI support lab: 144 pytest tests (up from 80) on Linux, ruff, shellcheck, secret scanning and newman (46/46 assertions) against both a host-run and a containerised API.
- Containerised a 4-service stack (API, moto, PostgreSQL, SFTP) with healthchecks; it reaches healthy in about 20 s in CI, and the 85.7 MB non-root image is published to GHCR on release.
- Defined 5 SLOs and 4 alert rules backed by CloudWatch metric filters and alarms; in a game day they detected an auth fault in 53 s and a latency fault in 137 s, and opened on-call issues automatically.
- Ran an end-to-end on-call loop (alert, issue, log-based diagnosis, fix, recovery, auto-closed issue): service recovered 143 s and 109 s after the fix was dispatched; issues were open for under 4 minutes.
- Automated ticket triage over 150 tickets with 96.7% category accuracy, 100% priority accuracy and 67.3% auto-matched to a KB article at 100% precision, plus SLA clocks and 13 escalation records.
- Generated KB drafts and post-incident reviews for 6 incidents that cover 100% of the hand-written articles' sections and pass the Help Center parser.
