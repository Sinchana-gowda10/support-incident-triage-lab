-- f03: move trips with impossible lengths (end before start, > 366 days) into quarantine
-- so they stop distorting the 183-day report. Owner confirms corrected dates later.

\echo '== 1. PRE-CHECK'
SELECT COUNT(*) AS invalid_rows
FROM travel_records WHERE end_date < start_date OR end_date - start_date + 1 > 366;

BEGIN;
\echo '== 2. BACKUP / QUARANTINE COPY'
CREATE TABLE IF NOT EXISTS quarantine_invalid_trip_lengths
    (LIKE travel_records, quarantined_at timestamptz NOT NULL DEFAULT now(), reason text);

INSERT INTO quarantine_invalid_trip_lengths
SELECT t.*, now(),
       CASE WHEN t.end_date < t.start_date THEN 'END_BEFORE_START' ELSE 'TOO_LONG' END
FROM travel_records t
WHERE t.end_date < t.start_date OR t.end_date - t.start_date + 1 > 366;

\echo '== 3. CHANGE'
DELETE FROM travel_records WHERE end_date < start_date OR end_date - start_date + 1 > 366;

\echo '== 4. POST-CHECK'
DO $$
DECLARE remaining int; quarantined int;
BEGIN
    SELECT COUNT(*) INTO remaining FROM travel_records
    WHERE end_date < start_date OR end_date - start_date + 1 > 366;
    SELECT COUNT(*) INTO quarantined FROM quarantine_invalid_trip_lengths WHERE quarantined_at = now();
    IF remaining > 0 THEN RAISE EXCEPTION 'post-check failed: % invalid rows remain', remaining; END IF;
    RAISE NOTICE 'post-check ok: % rows quarantined', quarantined;
END $$;
COMMIT;

-- ROLLBACK PLAN:
--   INSERT INTO travel_records SELECT record_id, firm_id, employee_id, country, start_date, end_date,
--          purpose, source, source_file, booking_ref, loaded_at
--   FROM quarantine_invalid_trip_lengths WHERE quarantined_at = '<timestamp>'
--   ON CONFLICT (record_id) DO NOTHING;
