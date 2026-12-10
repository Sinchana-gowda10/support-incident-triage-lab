# KB-005 - "Our report shows employees that are not ours" (data exposure)

**Applies to:** days-in-country report. **Related incident:** INC-005 (security, P1).

## Symptom
The days-in-country report lists employees from another company, or a read-only user can open the
firm-wide report.

## Cause in plain language
A change made the report trust the firm name in the request instead of the firm in the user's
login, and skipped the check that only firm administrators may run the report. This has been fixed:
reports are always limited to your own firm, and only firm administrators can run them.

## Resolution
* Fixed by CHG-005 (tenant filter from the login token, role check, automated regression test).
* Treat any copy of another firm's data as confidential: please delete it and confirm by reply.
  Our privacy officer has been notified per policy.

## Tier 1: resolve or route at first contact
1. **Do not** ask the client to send the report or screenshots containing other firms' data.
2. Record: who saw it, when, which report, approximate number of rows.
3. Route immediately to Tier 1.5 as **P1 - Security** and notify the security/privacy contact.
   No first-contact resolution.
