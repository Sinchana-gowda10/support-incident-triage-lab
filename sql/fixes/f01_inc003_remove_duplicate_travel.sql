-- f01 / CHG-003 / INC-003: remove duplicate travel rows created by a double SFTP load.
-- Safe production fix pattern (PostgreSQL reporting replica):
--   1. pre-check   2. backup   3. change in a transaction   4. post-check (guarded)   5. commit
-- Keeps the earliest-loaded copy of every natural key (employee_id, country, start_date, end_date).
-- Run: psql -v ON_ERROR_STOP=1 -d <replica uri> -f sql/fixes/f01_inc003_remove_duplicate_travel.sql

\echo '== 1. PRE-CHECK'
SELECT COUNT(*) AS travel_rows_before FROM travel_records;
SELECT COUNT(*) AS duplicate_rows_to_remove
FROM (SELECT ROW_NUMBER() OVER (PARTITION BY employee_id, country, start_date, end_date
                                ORDER BY loaded_at, record_id) AS rn
      FROM travel_records) r
WHERE rn > 1;

BEGIN;

\echo '== 2. BACKUP (rows to be deleted are copied first)'
CREATE TABLE IF NOT EXISTS backup_chg003_travel_records
    (LIKE travel_records, backed_up_at timestamptz NOT NULL DEFAULT now());

CREATE TEMP TABLE chg003_targets ON COMMIT DROP AS
SELECT record_id
FROM (SELECT record_id,
             ROW_NUMBER() OVER (PARTITION BY employee_id, country, start_date, end_date
                                ORDER BY loaded_at, record_id) AS rn
      FROM travel_records) r
WHERE rn > 1;

INSERT INTO backup_chg003_travel_records
SELECT t.*, now() FROM travel_records t JOIN chg003_targets x USING (record_id);

\echo '== 3. CHANGE'
DELETE FROM travel_records t USING chg003_targets x WHERE t.record_id = x.record_id;

\echo '== 4. POST-CHECK (inside the transaction; raises and aborts on failure)'
DO $$
DECLARE
    remaining int;
    targeted  int;
    backed_up int;
BEGIN
    SELECT COUNT(*) INTO remaining FROM (
        SELECT 1 FROM travel_records
        GROUP BY employee_id, country, start_date, end_date HAVING COUNT(*) > 1) g;
    SELECT COUNT(*) INTO targeted FROM chg003_targets;
    SELECT COUNT(*) INTO backed_up FROM backup_chg003_travel_records WHERE backed_up_at = now();
    IF remaining > 0 THEN
        RAISE EXCEPTION 'post-check failed: % duplicate groups remain', remaining;
    END IF;
    IF backed_up <> targeted THEN
        RAISE EXCEPTION 'post-check failed: backed up % rows but targeted %', backed_up, targeted;
    END IF;
    RAISE NOTICE 'post-check ok: removed % duplicate rows, % backed up, 0 duplicate groups remain', targeted, backed_up;
END $$;

COMMIT;

\echo '== 5. AFTER'
SELECT COUNT(*) AS travel_rows_after FROM travel_records;
SELECT COUNT(*) AS backup_rows_total FROM backup_chg003_travel_records;

-- ROLLBACK PLAN (only if the change must be reversed after COMMIT):
--   BEGIN;
--   INSERT INTO travel_records
--   SELECT record_id, firm_id, employee_id, country, start_date, end_date, purpose,
--          source, source_file, booking_ref, loaded_at
--   FROM backup_chg003_travel_records
--   WHERE backed_up_at = '<timestamp of this change>'
--   ON CONFLICT (record_id) DO NOTHING;
--   -- verify the count restored equals duplicate_rows_to_remove, then COMMIT;
