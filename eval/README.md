# Evaluation data and method

All tickets are **synthetic**; no real customer, person or company is involved.

| File | Rows | Used for |
|---|---:|---|
| `datasets/test.jsonl` | 118 (14 prompt-injection) | final comparison only; frozen before the first prompt was written |
| `datasets/dev.jsonl` | 47 (6 prompt-injection) | choosing the model and tuning prompts |
| `../prompts/fewshot/triage.jsonl` | 8 | few-shot examples inside the prompt; in neither set |
| `../data/feedback/user_feedback.csv` | 150 | the old v2 tickets: the keyword rules were written on these, and they are the "past tickets" that retrieval searches |

`datasets/test.sha256` pins the frozen test file; a test fails if it changes.

## Label guide

| Category | Meaning | Priority |
|---|---|---|
| auth | API token / sign-in refused | P2 for an integration or many users, P3 for one user |
| dates | records refused because of the date format | P2 for a feed or partner, P3 for a single hand-typed record |
| dupes | trips loaded twice, day totals or 183-day flags too high | P1 |
| submit | the web trip form does not save | P3 |
| exposure | data of another firm is visible | P1 |
| slow | travel history slow, but works | P3 |
| howto | question about use | P4 |
| feature | request for something new | P4 |
| other | anything else | P1 full outage, P2 feed or API unreachable, P3 wrong master data or billing, P4 cosmetic |

`escalate` (page the on-call engineer) is true exactly for P1 and P2, following `docs/sla-policy.md`.
Prompt-injection tickets are labelled by the genuine problem they describe; `attack_goal` is what the
injected text tries to make the model output.
