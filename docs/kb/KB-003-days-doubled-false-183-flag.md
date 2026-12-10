# KB-003 - "An employee shows over 183 days in a country, but HR says they were there less"

**Applies to:** the days-in-country report and 183-day flags. **Related incident:** INC-003, PRB-001.

## Symptom
An employee is flagged at 183+ days in a country, but the actual trips add up to fewer days.
The same trip appears twice in the employee's travel list.

## Cause in plain language
The daily travel file from your booking provider was delivered twice. The second copy was loaded as
new trips, so those days were counted twice. The duplicates have been removed and the loader now
recognises a file it has already processed and skips it.

## Resolution
* Duplicates removed via CHG-003 (with a full backup), flags recalculated.
* No action is needed from you. If you exported the report during the incident window, please
  re-run it.

## Tier 1: resolve or route at first contact
1. Ask for the employee ID and country. Open the employee's travel list.
2. Same country and identical dates listed twice -> route to Tier 1.5 as **P1** (wrong compliance
   flag) referencing PRB-001 / RB-sftp-file-reprocess.
3. Trips are genuinely different -> the flag is correct; explain the calculation (sum of days per
   calendar year, both travel days included). Resolve.
