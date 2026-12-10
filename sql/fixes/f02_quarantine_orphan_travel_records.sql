-- f02: move travel rows with no matching employee into a quarantine table.
-- Same safe pattern: pre-check, backup/quarantine copy, change in transaction, guarded post-check.

\echo '== 1. PRE-CHECK'
SELECT COUNT(*) AS orphan_rows
FROM travel_records t LEFT JOIN employees e ON e.employee_id = t.employee_id
WHERE e.employee_id IS NULL;

BEGIN;
\echo '== 2. BACKUP / QUARANTINE COPY'
CREATE TABLE IF NOT EXISTS quarantine_orphan_travel_records
    (LIKE travel_records, quarantined_at timestamptz NOT NULL DEFAULT now(), reason text);

INSERT INTO quarantine_orphan_travel_records
SELECT t.*, now(), 'employee_id not found'
FROM travel_records t LEFT JOIN employees e ON e.employee_id = t.employee_id
WHERE e.employee_id IS NULL;

\echo '== 3. CHANGE'
DELETE FROM travel_records t
WHERE NOT EXISTS (SELECT 1 FROM employees e WHERE e.employee_id = t.employee_id);

\echo '== 4. POST-CHECK'
DO $$
DECLARE remaining int;
BEGIN
    SELECT COUNT(*) INTO remaining
    FROM travel_records t LEFT JOIN employees e ON e.employee_id = t.employee_id
    WHERE e.employee_id IS NULL;
    IF remaining > 0 THEN RAISE EXCEPTION 'post-check failed: % orphans remain', remaining; END IF;
END $$;
COMMIT;

SELECT COUNT(*) AS quarantined_total FROM quarantine_orphan_travel_records;

-- ROLLBACK PLAN:
--   INSERT INTO travel_records SELECT record_id, firm_id, employee_id, country, start_date, end_date,
--          purpose, source, source_file, booking_ref, loaded_at
--   FROM quarantine_orphan_travel_records WHERE quarantined_at = '<timestamp>'
--   ON CONFLICT (record_id) DO NOTHING;
