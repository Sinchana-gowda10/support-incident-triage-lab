-- v06: data-isolation check - travel rows tagged to a different firm than the employee.
-- Any row here would surface in the wrong client's report.
SELECT t.record_id, t.firm_id AS travel_firm, e.firm_id AS employee_firm,
       t.employee_id, t.country, t.start_date, t.end_date, t.source_file
FROM travel_records t
JOIN employees e ON e.employee_id = t.employee_id
WHERE t.firm_id <> e.firm_id
ORDER BY t.employee_id;
