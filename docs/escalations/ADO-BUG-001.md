# ADO-BUG-001 - Days-in-country report returns other firms' data (tenant isolation)

| Field | Value |
|---|---|
| Work item type | Bug |
| Title | [SEC][P1] /reports/days-in-country ignores caller firm and role |
| Area path | MobilityTrack\API\Reports |
| Iteration | Hotfix |
| Severity | 1 - Critical |
| Priority | 1 |
| State | Closed (fixed by CHG-005) |
| Linked | INC-005, CHG-005, KB-005 |
| Raised by | Tier 1.5 application support |
| Assigned to | Tier 2 / API team |
| Tags | security; tenant-isolation; regression; customer-impacting |

## Repro steps
1. `POST /auth/token` as `ald-admin` (firm ALD, role firm_admin).
2. `GET /reports/days-in-country?firm=BRM&min_days=0` with `Authorization: Bearer <ALD token>`.
3. Observe HTTP 200 with rows where `firm_id = "BRM"`.
4. Repeat without `firm` -> rows for ALD, BRM and CDP.
5. Repeat step 4 with an `ald-viewer` token (role tier1_viewer) -> HTTP 200.

Postman: collection folder **Negative Tests** -> "Cross-firm report request denied (INC-005)",
"Tier 1 viewer cannot run firm report (INC-005)".

## Expected
* Report always scoped to the firm in the verified token.
* `?firm=<other firm>` -> 403 `FORBIDDEN_TENANT`, no rows in the body.
* Non-admin roles -> 403 `FORBIDDEN_ROLE` (least privilege).

## Actual (measured on the faulted build)
| Probe | HTTP | Rows | Other-firm rows | Other-firm employees |
|---|---|---|---|---|
| ALD admin, `firm=BRM` | 200 | 4330 | 4330 | 671 |
| ALD admin, no firm | 200 | 12812 | 7678 | 1204 |
| ALD viewer, no firm | 200 | 12812 | 7678 | 1204 |

newman Negative Tests: 5 of 16 assertions failed. CloudWatch Logs: 5 of 5 report requests returned
cross-firm rows (`cross_firm_rows > 0`).

## Evidence
`evidence/INC-005/report_probe_faulted.json`, `newman_negative_faulted.json|.xml|.txt`,
`cloudwatch_report_requests_faulted.json`.

## Business impact
Confidential travel patterns and tax-residency exposure of up to 1,204 employees of two other client
firms visible to a third firm. Contractual and data-protection breach risk; client trust impact.
Security officer notified at triage.

## Suspected cause (Tier 1.5 analysis)
Handler builds the query from the `firm` query parameter instead of the token's `firm_id`, and has no
role check. Suggested fix: derive tenant from the token only; reject mismatches; require firm_admin.

## Resolution
Fixed in CHG-005. After fix: 0 cross-firm rows in every probe; 403 for other-firm and viewer
requests; own-firm report unchanged (5134 rows). Regression tests: `tests/test_tenant_isolation.py`
and the Postman Negative Tests folder (0 failures).
