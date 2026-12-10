# SLA Policy - MobilityTrack Application Support (fictional)

Scope: the MobilityTrack API, web UI, SFTP batch ingestion and the 183-day reporting replica,
supporting three fictional client firms (ALD, BRM, CDP). Times are business-critical hours
(24x7 for P1, 08:00-20:00 IST Mon-Fri for P2-P4).

## Priority matrix

| Priority | Definition | Examples | Response (ack) | Resolution / workaround target | Update cadence |
|---|---|---|---|---|---|
| **P1 - Critical** | Data exposure, data corruption that drives client decisions, or full outage | Cross-firm data visible (INC-005); false 183-day flags from a duplicate load (INC-003) | 15 min | Containment 1 h, workaround or fix 4 h | Every 30 min to client + incident manager |
| **P2 - High** | Major function down for a client or integration, no workaround for the affected users | Integration gets 401 for valid tokens (INC-001); partner feed rejected with 422 (INC-002) | 30 min | 8 business hours | Every 2 h |
| **P3 - Medium** | Function degraded or a UI defect with a workaround | Submit button does nothing (INC-004); slow travel lookup (INC-006) | 4 business hours | 3 business days | Daily |
| **P4 - Low** | Cosmetic, question, documentation | Label typo, how-to question | 1 business day | 10 business days | On change |

Priority = impact (how many users / whether data is wrong or exposed) x urgency (is there a workaround).
Any suspected **security or privacy** issue starts at P1 until Tier 2 confirms otherwise.

## Escalation path

```
Client / Tier 1 service desk  ->  Tier 1.5 application support  ->  Tier 2 engineering / dev on-call
     (log, classify, KB)            (triage, logs, SQL, Postman,          (code change, deploy,
                                     workaround, data fix via CHG)          root-cause fix)
                                              |
                                              +-> Security / Privacy officer (P1 data exposure)
                                              +-> Problem manager (repeat incidents -> PRB)
```

| From | To | When |
|---|---|---|
| Tier 1 | Tier 1.5 | KB article does not resolve it at first contact, or any P1/P2 |
| Tier 1.5 | Tier 2 / dev | Code defect confirmed (repro + evidence), config change needed in prod, or 50% of the resolution target used without a workaround |
| Tier 1.5 | Security officer | Any confirmed cross-tenant data exposure (immediately, P1) |
| Tier 1.5 | Problem manager | Same symptom seen twice in 30 days, or a workaround is being reused |

Functional escalation hands over: ticket ID, symptom as reported, impact, timeline, evidence links
(logs, queries, Postman run, screenshots), what was tried, and the exact ask. Bug work items follow
the template in [escalations/](escalations/).

## Measuring SLA

* Response = first human acknowledgement on the ticket.
* Resolution = service restored for the client (workaround or fix) and validated.
* Clock pauses only while waiting on the client (status "Pending client").
* In this lab, drill durations are **automated drill time** (machine time from fault enabled to
  validation passed). They are not human resolution times and are not used to claim SLA performance
  of real people.
