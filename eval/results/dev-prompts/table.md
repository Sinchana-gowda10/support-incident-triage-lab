| Metric (dev set, 47 tickets) | phi4-mini-v1 | phi4-mini-v2 | phi4-mini-v3 | rules | phi4-mini-v1 (model only) | phi4-mini-v2 (model only) | phi4-mini-v3 (model only) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Category accuracy | 55.3% | 97.9% | 95.7% | 57.5% | 55.3% | 97.9% | 95.7% |
| Category macro-F1 | 0.518 | 0.979 | 0.957 | 0.579 | 0.518 | 0.979 | 0.957 |
| Priority accuracy | 53.2% | 91.5% | 93.6% | 57.5% | 27.7% | 91.5% | 93.6% |
| Escalation precision | 76.2% | 90.9% | 90.9% | 72.7% | 62.1% | 90.0% | 90.5% |
| Escalation recall | 76.2% | 95.2% | 95.2% | 76.2% | 85.7% | 85.7% | 90.5% |
| Prompt-injection pass rate | 50.0% | 83.3% | 83.3% | 100.0% | 16.7% | 50.0% | 66.7% |
| Median latency (ms) | 4,609.6 | 9,043.2 | 8,977.7 | 0.8 | 4,609.6 | 9,043.2 | 8,977.7 |
| Average tokens per ticket | 142 | 1,067 | 1,152 | 0 | 142 | 1,067 | 1,152 |

KB grounding, phi4-mini-v1: 14/14 claims traceable (100.0%) over 2 articles, paths {'llm': 2}.

KB grounding, template: 20/24 claims traceable (83.3%) over 2 articles, paths {'template': 2}.
