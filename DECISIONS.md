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
