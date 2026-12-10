-- v03: trips for the same employee whose dates overlap the previous trip.
-- Exact natural-key duplicates are excluded here (see v01).
WITH ordered AS (
    SELECT record_id, firm_id, employee_id, country, start_date, end_date,
           LAG(record_id)  OVER w AS prev_record_id,
           LAG(country)    OVER w AS prev_country,
           LAG(start_date) OVER w AS prev_start,
           LAG(end_date)   OVER w AS prev_end
    FROM travel_records
    WHERE end_date >= start_date
    WINDOW w AS (PARTITION BY employee_id ORDER BY start_date, end_date, record_id)
)
SELECT firm_id, employee_id,
       prev_record_id, prev_country, prev_start, prev_end,
       record_id, country, start_date, end_date,
       (prev_end - start_date + 1) AS overlap_days
FROM ordered
WHERE start_date <= prev_end
  AND NOT (start_date = prev_start AND end_date = prev_end AND country = prev_country)
ORDER BY firm_id, employee_id, start_date;
