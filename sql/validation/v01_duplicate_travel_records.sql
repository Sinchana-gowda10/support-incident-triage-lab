-- v01: duplicate travel records by natural key (employee_id, country, start_date, end_date).
-- Lists every EXTRA copy (rn > 1) with the files involved - the rows a fix would remove.
WITH ranked AS (
    SELECT t.*,
           ROW_NUMBER() OVER (PARTITION BY employee_id, country, start_date, end_date
                              ORDER BY loaded_at, record_id)              AS rn,
           COUNT(*)     OVER (PARTITION BY employee_id, country, start_date, end_date) AS copies,
           MIN(loaded_at) OVER (PARTITION BY employee_id, country, start_date, end_date) AS first_loaded_at
    FROM travel_records t
)
SELECT firm_id, employee_id, country, start_date, end_date, copies,
       record_id AS duplicate_record_id, source_file, loaded_at, first_loaded_at
FROM ranked
WHERE rn > 1
ORDER BY firm_id, employee_id, start_date;
