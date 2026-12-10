# KB-006 - "Employee travel history takes several seconds to load"

**Applies to:** employee travel view and `GET /employees/{id}/travel`. **Related incident:** INC-006.

## Symptom
Opening an employee's travel history (or "Show days" on the web page) takes several seconds;
integrations calling the endpoint time out under load.

## Cause in plain language
After a change, the system looked through every travel record of every client to find one
employee's trips, instead of going straight to that employee's records. Fixed in CHG-006; lookups
now read only the employee's own records.

## Resolution
* Fixed permanently; no client action needed.
* Integrations: keep client timeouts at 10 s or more and retry once on timeout.

## Tier 1: resolve or route at first contact
1. Get the employee ID, time of the slow request and the `x-request-id` header if available.
2. One slow request -> ask the user to retry; resolve if normal.
3. Consistently slow for everyone -> route to Tier 1.5 as **P3** (P2 if integrations are failing);
   Tier 1.5 checks latency p95 per route (RB-log-search-athena-style, query a03).
