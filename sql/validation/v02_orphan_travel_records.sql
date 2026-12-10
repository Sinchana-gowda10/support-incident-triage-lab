-- v02: travel records whose employee does not exist in the employees table.
SELECT t.record_id, t.firm_id, t.employee_id, t.country, t.start_date, t.end_date, t.source_file
FROM travel_records t
LEFT JOIN employees e ON e.employee_id = t.employee_id
WHERE e.employee_id IS NULL
ORDER BY t.employee_id, t.start_date;
