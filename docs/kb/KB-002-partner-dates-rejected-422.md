# KB-002 - "Travel records from our HR feed are rejected (422)"

**Applies to:** partner feeds posting to `POST /travel`. **Related incident:** INC-002.

## Symptom
Records are rejected with `422` and error code `VALIDATION_DATE_FORMAT`, message
"start_date '15-12-2026' is not a valid date".

## Cause in plain language
Your system sends dates as day-month-year (`15-12-2026`). For a period MobilityTrack accepted only
year-month-day (`2026-12-15`), so these records were refused. MobilityTrack now accepts both and
stores the date as `2026-12-15`.

## Resolution
* Fixed by CHG-002. Re-send the rejected records; nothing is duplicated if a record was already
  accepted (same employee, country and dates = same record).
* Recommended long term: send ISO 8601 (`YYYY-MM-DD`), which is unambiguous.

## Tier 1: resolve or route at first contact
1. Ask for one example payload and the response body.
2. Date like `2026-13-45` or `31-02-2026` (impossible date) -> data error at the source; ask the
   client to correct it. Resolve.
3. Valid `DD-MM-YYYY` dates rejected -> route to Tier 1.5 as **P2** (integration down).
