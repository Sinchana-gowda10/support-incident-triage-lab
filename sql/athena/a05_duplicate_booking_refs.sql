-- a05 (Athena-style): row-level check - booking references present in more than one delivered file.
SELECT booking_ref,
       employee_id,
       country,
       start_date,
       end_date,
       COUNT(DISTINCT "$path") AS files
FROM travel_raw
GROUP BY booking_ref, employee_id, country, start_date, end_date
HAVING COUNT(DISTINCT "$path") > 1
ORDER BY employee_id
LIMIT 100;
