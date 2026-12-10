# RB-safe-sql-production-fix - Changing production data safely

Use for any UPDATE/DELETE on the reporting replica (or any production database). A data fix is a
**change**: it needs a CHG record, a peer review of the script and an agreed window.

## The pattern (see `sql/fixes/f01_inc003_remove_duplicate_travel.sql`)
1. **Pre-check** - count exactly the rows you expect to touch and write the number in the CHG.
2. **Backup** - copy the affected rows into a `backup_<chg>_<table>` table (never dropped by the script).
3. **Change inside a transaction** - `BEGIN; ... ;` using a temp target list so the DELETE/UPDATE
   uses the same rows that were backed up.
4. **Post-check inside the transaction** - a `DO $$ ... RAISE EXCEPTION ... $$` block that fails if
   the result is wrong (e.g. duplicates remain, backup count != targeted count). With
   `psql -v ON_ERROR_STOP=1` an exception aborts and nothing is committed.
5. **Commit**, then re-run the validation query and attach the transcript to the CHG.
6. **Rollback plan** - written in the script footer: re-insert from the backup table with
   `ON CONFLICT DO NOTHING`, then verify counts.

## Running it
```
psql -X -v ON_ERROR_STOP=1 -d "<replica uri>" -f sql/fixes/f01_inc003_remove_duplicate_travel.sql
```
In the lab: `replica.run_psql_script(Path("sql/fixes/f01_..."))` returns the exit code and transcript
(saved as `evidence/INC-003/f01_safe_fix_transcript.txt`).

## Checklist before running
- [ ] CHG approved, window agreed, client informed if user-visible
- [ ] Script reviewed by a second person; pre-check count matches the incident evidence
- [ ] Script is idempotent (safe to re-run: second run touches 0 rows)
- [ ] Source of truth fixed too (here: DynamoDB), otherwise the next sync re-creates the problem
- [ ] Validation query ready (`sql/validation/v00_data_quality_summary.sql`)

## Never
* Run ad-hoc DELETE/UPDATE without a WHERE clause proven by a SELECT first.
* Drop the backup table in the same change.
* "Fix" data in the replica only while the upstream cause is still active.
