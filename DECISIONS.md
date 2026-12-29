# DECISIONS

Choices made while building v3.0.0, one line of reasoning each.

| # | Decision | Reason |
|---|---|---|
| 1 | The test set (118 tickets) was written and committed before any LLM prompt existed; a SHA-256 file pins it. | Keeps the final comparison out-of-sample and makes later edits visible. |
| 2 | `escalate` is labelled true exactly for P1 and P2. | That is what docs/sla-policy.md says needs an immediate engineer response, so the keyword rules can be scored on it too. |
