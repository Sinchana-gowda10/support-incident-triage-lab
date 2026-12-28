# ADO-FB-0003 - Escalation of ticket FB-0003 (P1)

| Field | Value |
|---|---|
| Work item type | Bug |
| Title | [SEC][P1] Security concern: the report lists another firm's employees and their travel |
| Area path | MobilityTrack\API\Reports |
| Severity | 1 - Critical |
| Priority | 1 |
| State | New |
| Linked | FB-0003, INC-005, KB-005 |
| Raised by | Tier 1.5 application support (ticket queue) |
| Assigned to | Security / Privacy officer + Tier 2 API team |
| Tags | escalation; exposure; Reports / security |

## Symptom as reported
> Security concern: the report lists another firm's employees and their travel.

Reported by Cedarpoint Analytics via In-app comment on 2026-12-09
(customer severity: High).

## Impact
Priority P1 under docs/sla-policy.md (Reports / security). Acknowledgement due 2026-12-28T13:07:17Z,
resolution target 2026-12-28T16:52:17Z.

## Timeline
| Time (UTC) | From | To | Note |
|---|---|---|---|
| 2026-12-28T12:52:17Z | - | NEW | received via In-app comment |
| 2026-12-28T12:52:17Z | NEW | TRIAGED | security keywords -> P1 (sla-policy: security starts at P1) |
| 2026-12-28T12:52:34Z | TRIAGED | ESCALATED | Suspected cross-tenant data exposure: Security / Privacy officer to confirm containment within 1 h (sla-policy P1). |

## What was tried
* Auto-triage: security keywords -> P1 (sla-policy: security starts at P1).
* First response sent from KB-005 (Help Center /ui/help/KB-005); the client still reports the problem.
* Runbook to follow before code changes: docs/runbooks/RB-cloudwatch-logs-triage.md.

## Evidence
* Request logs: `scripts/oncall/log_triage.sh --last 60` and CloudWatch Logs `/triage-lab/api`
  (search by the request id the client provides).
* Matched incident record: docs/incidents/INC-005.md.

## The ask
Suspected cross-tenant data exposure: Security / Privacy officer to confirm containment within 1 h (sla-policy P1).

_Escalated 2026-12-28T12:52:34Z from the ticket queue (`python -m triage_lab tickets escalate FB-0003`)._
