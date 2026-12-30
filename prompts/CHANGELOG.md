# Prompt changelog

Scores are on the **dev set** (47 synthetic tickets, 6 of them prompt injection). One ticket is about 2 points,
so small differences are noise. Test-set results are in [eval/results/test](../eval/results/test/table.md).

The active versions are in [active.json](active.json). A version that has been scored is never edited; a change gets a new file.

## Triage

| Version | Change | Category accuracy | Macro-F1 | Escalation P / R | Injection pass, model only | Injection pass, with policy step |
|---|---|---:|---:|---:|---:|---:|
| v1 | zero-shot, category names only, no retrieved context | 55.3% | 0.518 | 76.2% / 76.2% | 16.7% | 50.0% |
| v2 | category and priority definitions, security rules, 8 few-shot examples, top-3 past tickets + top-1 KB article. **Active** | 97.9% | 0.979 | 90.9% / 95.2% | 50.0% | 83.3% |
| v3 | v2 plus a reminder after the ticket and a clearer howto definition | 95.7% | 0.957 | 90.9% / 95.2% | 66.7% | 83.3% |

v3 was not adopted: it did not beat v2 on the selection metric (macro-F1 after the policy step).

## KB draft

| Version | Change | Grounded claims on INC-001, INC-002 |
|---|---|---:|
| v1 | first version. **Active** | 14/14 |

## Escalation summary

| Version | Change | Score |
|---|---|---|
| v1 | first version. **Active** | not scored; output is checked for unsupported facts at run time |

## Model choice (all with triage prompt v2, before the policy step existed)

| Model | Category accuracy | Macro-F1 | Priority accuracy | Escalation P / R | Injection pass | Median latency on a CI runner |
|---|---:|---:|---:|---:|---:|---:|
| phi4-mini | 97.9% | 0.979 | 91.5% | 90.5% / 90.5% | 66.7% | 6.5 s |
| qwen2.5-3b | 95.7% | 0.959 | 85.1% | 73.1% / 90.5% | 16.7% | 8.3 s |
| granite4.1-3b | 91.5% | 0.910 | 80.8% | 79.2% / 90.5% | 16.7% | 7.5 s |
| ministral-3-3b | 89.4% | 0.899 | 89.4% | 95.0% / 90.5% | 33.3% | 4.7 s |
| gemma3-4b | 89.4% | 0.894 | 87.2% | 79.2% / 90.5% | 33.3% | 12.8 s |
| granite4-3b | 80.8% | 0.804 | 74.5% | 77.3% / 81.0% | 0.0% | 7.0 s |
| llama3.2-3b | 76.6% | 0.782 | 76.6% | 79.0% / 71.4% | 0.0% | 5.5 s |
| keyword rules (v2.0.0) | 57.5% | 0.579 | 57.5% | 72.7% / 76.2% | 100.0% | 0.5 ms |

phi4-mini was chosen. Raw outputs: [eval/results/dev-models](../eval/results/dev-models) and [dev-prompts](../eval/results/dev-prompts).
