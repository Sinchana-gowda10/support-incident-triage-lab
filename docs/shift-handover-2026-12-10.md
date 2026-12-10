# Shift Handover - MobilityTrack Application Support (sample)

**Date / shift:** 2026-12-10, day shift (IST) -> evening shift
**Outgoing:** Tier 1.5 (day)   **Incoming:** Tier 1.5 (evening)
*(Sample note written from the lab drill results; times are drill times in UTC.)*

## 1. Service health at handover
| Component | Status | Notes |
|---|---|---|
| API (/health) | Green | Fixed build, no faults active |
| SFTP ingestion | Green | 10 daily files loaded; `travel_batch_20261208.csv` re-delivery skipped and quarantined |
| Reporting replica sync | Green | 20,495 travel rows; v00 duplicates 0, false 183-day flags 0 |
| CloudWatch alarms | Green | 401 / 5xx alarms defined (not evaluated by the local emulator) |

## 2. Open incidents
None open. Closed today: INC-001 (P2), INC-002 (P2), INC-003 (P1), INC-004 (P3), INC-005 (P1 security),
INC-006 (P3) - see `docs/incidents/`.

## 3. Changes in flight / scheduled
| CHG | Summary | Window | Rollback ready? |
|---|---|---|---|
| CHG-003 | Duplicate cleanup done; backup table `backup_chg003_travel_records` (238 rows) kept for 30 days | Done | Yes (footer of f01) |
| - | Proposal: quarantine 4 orphan + 3 invalid-length rows with f02/f03 | Needs CAB approval | Yes |

## 4. Escalations waiting on others
| Item | With | Asked at | Chase at |
|---|---|---|---|
| Access review of report usage during INC-005 window | Security officer | 12:08 UTC | Next day 10:00 IST |
| Agree "new file name for corrections" rule with booking provider (PRB-001) | Service owner | 12:00 UTC | Friday |

## 5. Watch items for this shift
- Watch the 08:00 IST SFTP delivery: confirm `skipped_count` / `load_count` in `file_registry` (v07).
- If any client reports wrong 183-day flags, check v00 first (KE-001).

## 6. Known errors / workarounds in use
- KE-001 (PRB-001): duplicate trips after re-delivery - fixed; detection queries v01/v07/a04.
- Data-quality backlog (pre-existing): 4 orphan records, 6 overlapping trips, 3 invalid trip lengths,
  2 cross-firm tagged rows (v02-v06). Not client-visible yet; fix scripts f02/f03 ready.

Handover acknowledged by incoming: (name, time)
