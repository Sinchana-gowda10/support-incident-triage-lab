# DECISIONS

Choices made while building v3.0.0, one line of reasoning each.

| # | Decision | Reason |
|---|---|---|
| 1 | The test set (118 tickets) was written and committed before any LLM prompt existed; a SHA-256 file pins it. | Keeps the final comparison out-of-sample and makes later edits visible. |
| 2 | `escalate` is labelled true exactly for P1 and P2. | That is what docs/sla-policy.md says needs an immediate engineer response, so the keyword rules can be scored on it too. |
| 3 | gitleaks allow-list for values matching `RB-[a-z0-9-]+` only. | Its two hits in the v2 history are the runbook file name `RB-api-401-triage` next to the word "auth"; not a credential. |
| 4 | The client is a small `requests` wrapper for `/v1/chat/completions` instead of the `openai` package. | `requests` is already a dependency; any OpenAI-compatible server works by changing `LLM_BASE_URL` / `LLM_MODEL`. |
| 5 | The LLM is opt-in (`--llm` on ticket commands, `LLM_BASE_URL` for KB drafts). | Rules answer in milliseconds and need no model server, so nothing that worked in v2 changes by default. |
| 6 | Structured output uses the server's JSON-schema mode and is validated again locally. | A server may ignore `response_format`; the local check is what the guardrail relies on. |
| 7 | Model: `phi4-mini` (3.8B, 2.5 GB, Q4). | Best of seven models of 3-4B on the dev set with the same prompt (v2): 97.9% category accuracy, 0.979 macro-F1, best injection resistance. Runner-up qwen2.5:3b had 95.7%. Table in prompts/CHANGELOG.md. |
| 8 | Priority range per category and `escalate = P1/P2` are enforced in code after the model answers; the raw model answer is kept and scored separately. | They are fixed rules in docs/sla-policy.md. A 3B model breaks them now and then, and a ticket can talk it into doing so. |
| 9 | Terraform keeps local state and targets LocalStack 4.14.0. | Nothing outlives the CI runner; 4.14.0 is a community image that starts without an account token. |
| 10 | Alarm thresholds in Terraform are read from monitoring/slo.yaml. | One source for the Python rule engine and the alarms. |
| 11 | The app keeps creating its own tables on moto when Terraform is not used. | The local lab and the compose stack must keep working without Terraform. |
| 12 | The canary compares the candidate with the SLO limits (error rate 0.5%, p95 1000 ms) and needs at least 3 errors, or 20 latency samples. | One failed request should not undo a release; three in a small sample should. |
| 13 | The broken test release has a typo in the DynamoDB index name. | `/health` stays green, so only the canary check can catch it. |
| 14 | A version tag now triggers deploy.yml instead of release.yml; release.yml is manual and has the same approval gate. | Otherwise a tag would publish an image without staging, canary and approval. |
| 15 | newman, SFTP and all six drills also run inside pytest (tests/test_lab_end_to_end.py). | These modules had 0% coverage although they are the core of the lab; the drills assert their real validation result. |
| 16 | shellcheck runs in CI only. | Windows Application Control blocks the binary on the build PC. |
| 17 | `defaults.run.shell: bash` in the workflows. | Without it a failing `pytest` or `newman` in front of `| tee` does not fail the step. |
| 18 | Triage prompt v2 is active, not v3. | Selection rule: highest dev macro-F1 after the policy step (v2 0.979, v3 0.957; one ticket apart), same injection pass rate, fewer tokens. Only v2 was run on the test set. |
| 19 | CI runs pytest in three parallel shards and fails below 75% coverage. | The end-to-end drills would otherwise double the job time. |
| 20 | The production approval is left to the repository owner. | The gate exists so that a person decides; approving it by script would record a human approval that did not happen. |
| 21 | INC-007 has no customer KB article and is not one of the injectable app faults. | It is a deploy configuration fault; the Help Center is for problems a user can act on. It is reproduced with a Compose override. |
| 22 | The INC-007 record uses the second drill run. | The first run showed that the log hid the cause; the log was fixed, then the drill was repeated. Both runs are linked. |
