# REPORT v1.1.0 - support-incident-triage-lab

All values below were measured on 2026-12-19 from the code, the generated files, pytest, git and the GitHub API.

## Results

| Item | Measured value |
|---|---|
| Feedback tickets | 150 (`data/feedback/user_feedback.csv`, 3 fictional client firms, 2026-09-01 to 2026-12-18) |
| Themes | 8 (TF-IDF + KMeans, k=12 merged by label). Purity against the generator's hidden labels: 0.8267 |
| User stories | 10 (10 with Given/When/Then criteria and RICE): 5 P1, 3 P2, 2 P3; 9 done, 1 in backlog |
| Help articles | 6 (`/ui/help`, built from KB-001 to KB-006; internal Tier 1 sections omitted) |
| Known issues | 8 (`/ui/known-issues`): 6 resolved (CHG-001 to CHG-006), 2 open with workarounds (KI-007, KI-008) |
| Help tooltips | 14 on `/ui` (11 fields and buttons, 3 table columns) |
| New tests | 33: 13 feedback, 3 backlog, 6 help routes, 8 Playwright browser tests, 3 traceability |
| Test run | `python -m pytest -q`: **80 passed**, 0 failed, 0 skipped (99.09 s) |
| Commits | 23 up to the v1.1.0 tag, of which 5 are the v1.1.0 feature and doc commits; this report was committed after the tag (report-only commits) |
| Contributors API | `GET /repos/Sinchana-gowda10/support-incident-triage-lab/contributors`: only `Sinchana-gowda10` |
| Attribution check | `git log --all`: 0 matches for Co-Authored-By / Claude / Anthropic; single author `Sinchana H M`; 0 matches in the v1.1.0 tag message and release notes |
| Secret scan | AKIA key ids, `aws_secret_access_key`, `PRIVATE KEY`, `password=` over the v1.1.0 commits: 0 matches. Over the full history, the only matches are from v1.0.0: `password=config.SFTP_PASSWORD` (a variable for the local demo SFTP server) and the earlier report describing its scan. No credentials found |
| Release | https://github.com/Sinchana-gowda10/support-incident-triage-lab/releases/tag/v1.1.0 (published, not draft) |

## Themes

| # | Theme | Tickets | Incident-driven (share in incident week) | Closest incident (cosine similarity) |
|---|---|---:|---|---|
| 1 | Feature requests (alerts, export, year) | 32 | no (22%) | INC-003 (0.39) |
| 2 | Submit button does nothing | 32 | yes (62%) | INC-004 (0.58) |
| 3 | Slow travel history | 21 | no (43%) | INC-006 (0.51) |
| 4 | Partner date format rejected (422) | 17 | yes (53%) | INC-002 (0.68) |
| 5 | Integration 401 / token rejected | 16 | yes (81%) | INC-001 (0.59) |
| 6 | Duplicate trips and false 183-day flags | 15 | yes (67%) | INC-003 (0.48) |
| 7 | Other firms' data in reports | 11 | yes (82%) | INC-005 (0.39) |
| 8 | How-to and field help questions | 6 | no (17%) | none |

Incidents are linked when cosine similarity is 0.15 or more. A theme is incident-driven when at least half of its tickets arrive in the incident week (7-14 Dec 2026, as defined in `triage_lab/feedback.py`). Feature requests share 183-day wording with INC-003 but are steady demand, not an incident spike.
Slow travel history is an early-warning theme: 12 of its 21 tickets arrived before the incident week.

## Facts for resume

- Clustered 150 user tickets from 3 client firms into 8 themes with TF-IDF and KMeans (scikit-learn), reaching 0.83 purity against hidden labels and linking all 6 production incidents to their themes by cosine similarity.
- Found that complaints about slow travel history came before the incident: 12 of 21 tickets arrived before the incident week.
- Wrote 10 user stories with Given/When/Then acceptance criteria and RICE scores taken from feedback volumes, ranked into a backlog of 5 P1, 3 P2 and 2 P3 items.
- Shipped in-app self-service help: 14 field tooltips, a 6-article Help Center generated from KB articles and an 8-item Known issues page, tested with 8 Playwright browser tests.
- Wrote a test plan with a traceability matrix covering 10 user stories and 6 incidents, enforced by an automated check that every test is traced; 80 of 80 tests pass.
- Published release v1.1.0 with release notes covering features, fixes and known issues.
