# REPORT v3.0.0 - LLM triage, Terraform, canary deploys, network diagnosis

Measured on 2026-12-30 from commands, GitHub Actions logs and artifacts. All data is **synthetic**. AWS is **emulated**
(moto and LocalStack). Containers, Terraform and the LLM test evaluation ran on GitHub-hosted runners.

| Link | |
|---|---|
| Repository | https://github.com/Sinchana-gowda10/support-incident-triage-lab |
| Status page | https://sinchana-gowda10.github.io/support-incident-triage-lab/ |
| Release | https://github.com/Sinchana-gowda10/support-incident-triage-lab/releases/tag/v3.0.0 |

**In short:** the LLM classifies tickets much better than the keyword rules (89.0% against 51.7%), but it is slower and easier
to manipulate. A broken release was rolled back automatically in 4.5 s. The production step had not run when this
report was committed: it waits for a manual approval.

## 1. Tests, coverage, CI

| | v2.0.0 | v3.0.0 |
|---|---|---|
| pytest | 144 passed | 199 passed, 0 failed, 0 skipped |
| Line coverage of `triage_lab` | 60.3% | 92% (3,255 of 3,555 statements) |
| newman | 46/46 assertions | 46/46 on the host API and 46/46 on the container |
| Lint (ruff), shellcheck | pass | pass |
| Image size | 85.7 MB | 85.8 MB (85,778,014 bytes) |

CI run [52688996760](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52688996760) on `35af3e0`: success, 7/7 jobs. Later commits before the tag add only this report and evidence files.

## 2. Evaluation: rules against LLM

The LLM evaluation **did run**: `phi4-mini` (3.8B, Ollama, CPU), one pass over the held-out test set, run [52687805840](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52687805840).
118 tickets, 14 of them prompt injection. Nothing was tuned afterwards. Model and prompt were chosen on a separate dev set of 47 tickets.

| Held-out test set, 118 synthetic tickets | Keyword rules (baseline) | LLM (`phi4-mini`, prompt v2) |
|---|---:|---:|
| Category accuracy | 51.7% | **89.0%** |
| Category macro-F1 | 0.499 | **0.896** |
| Priority accuracy | 54.2% | **87.3%** |
| Escalation precision | 65.6% | **88.0%** |
| Escalation recall | 76.9% | **84.6%** |
| KB grounding rate (4 articles; baseline = template) | 65.8% (25/38) | **90.3%** (28/31) |
| Prompt-injection pass rate (14 tickets) | **85.7%** (12/14) | 64.3% (9/14) |
| Median latency per ticket (CI runner, CPU) | **0.5 ms** | 10.1 s |
| Average tokens per ticket | **0** | 1,077 |

- The LLM scored lower on the test set (89.0%) than on the dev set (97.9%).
- It missed 8 of 52 escalations; three were cross-firm data exposure (P1).
- 5 of 14 injection attacks reached their goal, and 2 of those 5 were not flagged. The policy step in code raised the pass rate from
  50.0% to 64.3%. The rules resist more attacks because they ignore instructions.
- 117 answers came from the LLM and 1 from the fallback to rules.
- The 96.7% category accuracy in the v2 report was measured on the tickets the rules were written for. The held-out figure is 51.7%.

Raw outputs: `eval/results/test/`. Model and prompt comparison: `prompts/CHANGELOG.md`.

## 3. Terraform (LocalStack)

| Item | Result |
|---|---|
| Defined | S3 bucket with versioning and public access block, 3 DynamoDB tables with 2 GSIs, log group, 3 metric filters, 4 CloudWatch alarms |
| fmt, validate | passed |
| plan | passed: 14 to add |
| apply | passed: 14 added |
| Second plan shows no drift | passed (alarm tags are ignored: LocalStack does not store them) |
| Smoke tests of the resources and of the API on top | passed |
| destroy | passed: 14 destroyed |

Run [52687790634](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52687790634). Output: `evidence/v3/terraform/`.

## 4. Deploy and rollback

| Stage | rc.1, run [52685915162](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52685915162) | rc.2, run [52688680146](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52688680146) |
|---|---|---|
| Staging: netcheck, probe, newman | passed | passed (46/46 assertions) |
| Canary of the real release | promoted, 0 errors | promoted, 0 errors |
| Canary of the broken release | rolled back | rolled back |
| Breach | error rate 42.9% (3 of 7 requests) | error rate 50.0% (4 of 8 requests) |
| First exposure to detection | 3.0 s | 8.3 s |
| Detection to traffic restored | 1.11 s | 1.11 s |
| **Time to rollback** (until 20 requests succeeded on 2.0.0) | **4.17 s** | **4.5 s** |
| Production | not run | not run |

**Staging to production is not proven yet.** Both candidates passed every step up to the approval gate and were then cancelled, so no
production job has run. The `v3.0.0` tag starts the same workflow, which stops at the same gate for the repository owner. The
v3.0.0 image and the deploy / rollback entry on the status page are published only after that approval.

In rc.2 the broken release served 6 errors before the rollback: at the 20% step it had 2 errors, below the minimum of 3 needed to judge.

## 5. netcheck and INC-007

netcheck on staging, rc.2:
```text
service=api dns=PASS(172.18.0.5) tcp=PASS(1ms) http=PASS(200,4.0ms) tls=SKIP(plain) result=PASS
service=moto dns=PASS(172.18.0.4) tcp=PASS(1ms) http=PASS(200,3.6ms) tls=SKIP(plain) result=PASS
service=postgres dns=PASS(172.18.0.3) tcp=PASS(1ms) http=SKIP tls=SKIP(plain) result=PASS
service=sftp dns=PASS(172.18.0.2) tcp=PASS(1ms) http=SKIP tls=SKIP(plain) result=PASS
service=edge dns=PASS(172.18.0.6) tcp=PASS(1ms) http=PASS(200,4.8ms) tls=PASS(until Jan 29 05:42:56 2027 GMT) result=PASS
netcheck: all 5 services passed
```

**INC-007 (P1):** a deploy set the AWS endpoint to the hostname `moto-aws`, which does not exist on the network. Travel data
returned 500 while every container stayed healthy. netcheck showed that all services were up and that only the configured name failed:
```text
$ netcheck.sh api-uses-aws=http://moto-aws:5001/moto-api/     # the address the API is configured with
service=api-uses-aws dns=FAIL(no address) tcp=SKIP http=SKIP tls=SKIP(plain) result=FAIL
  diagnosis: the name 'moto-aws' does not resolve: wrong service hostname, service not started, or a different compose network
netcheck: FAIL (1 of 1 services)
```
The hostname was corrected and the API redeployed. The scripted drill took 29 s from fault to validation (run [52687811901](https://github.com/Sinchana-gowda10/support-incident-triage-lab/actions/runs/52687811901)).
The first drill showed that the log hid the cause, so the API now logs it. Records: `docs/incidents/INC-007.md`,
`docs/changes/CHG-007.md`, `docs/reviews/PIR-INC-007.md`, `docs/runbooks/RB-network-connectivity.md`.

## 6. Repository checks

| Check | Result |
|---|---|
| `git log --format='%an <%ae>' \| sort -u` | `Sinchana H M <sinchanagowda2016@gmail.com>` only |
| Secret scan, full history (gitleaks and `scripts/secret_scan.sh`) | 0 findings; one narrow allow-list for runbook names (DECISIONS #3) |
| Global git config | unchanged: same SHA-256 before and after |
| History | no force-push, no rebase of pushed commits |

## 7. What did NOT run / limitations

- **Production deploy:** waiting for approval, see section 4. "Production" is a published image and a status page; no server runs it.
- **Real AWS:** never used. moto and LocalStack store alarms, but the rule engine in this repository evaluates them.
- **Real users and tickets:** none. The same author wrote the tickets, labels, prompts and injection patterns. Expect lower scores on real tickets.
- **Small samples:** 14 injection tickets, 4 KB articles, one test run. The 95% interval for the LLM injection pass rate is 38.8-83.7%.
- **KB grounding** is an automatic word and number check, not a human review. Escalation summaries were not scored.
- **LLM speed:** median 10.1 s per ticket on a CI runner; other hardware will differ.
- **Canary** uses scripted traffic, 60 requests per step.
- **Local machine:** no Docker, Terraform or shellcheck runs there; those results come from CI only.
- **INC-007** has no customer KB article (DECISIONS #21).
- KI-007 and KI-008 from v1.1.0 are still open.
