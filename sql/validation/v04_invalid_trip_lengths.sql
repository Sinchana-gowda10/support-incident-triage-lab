-- v04: impossible trip lengths (end before start, or longer than 366 days).
SELECT record_id, firm_id, employee_id, country, start_date, end_date,
       (end_date - start_date + 1) AS trip_days,
       CASE WHEN end_date < start_date THEN 'END_BEFORE_START' ELSE 'TOO_LONG' END AS issue
FROM travel_records
WHERE end_date < start_date
   OR end_date - start_date + 1 > 366
ORDER BY firm_id, employee_id;
