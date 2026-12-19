# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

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
