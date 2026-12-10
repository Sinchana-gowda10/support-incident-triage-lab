-- v05: employees at or above 183 days in a country in 2026 (tax-residency risk flag).
-- days_reported  = what reporting shows (sums raw rows)
-- days_dedup     = same sum counting each natural key once
-- false_flag     = flagged only because of duplicate rows (INC-003 signature)
WITH valid AS (
    SELECT t.firm_id, t.employee_id, t.country, t.start_date, t.end_date,
           LEAST(t.end_date, DATE '2026-12-31') - GREATEST(t.start_date, DATE '2026-01-01') + 1 AS days_2026
    FROM travel_records t
    WHERE t.end_date >= t.start_date
      AND t.end_date >= DATE '2026-01-01' AND t.start_date <= DATE '2026-12-31'
),
reported AS (
    SELECT firm_id, employee_id, country, SUM(days_2026) AS days_reported, COUNT(*) AS trips
    FROM valid GROUP BY firm_id, employee_id, country
),
dedup AS (
    SELECT firm_id, employee_id, country, SUM(days_2026) AS days_dedup
    FROM (SELECT DISTINCT firm_id, employee_id, country, start_date, end_date, days_2026 FROM valid) d
    GROUP BY firm_id, employee_id, country
)
SELECT r.firm_id, r.employee_id, e.full_name, r.country, r.trips,
       r.days_reported, d.days_dedup,
       (d.days_dedup < 183) AS false_flag,
       RANK() OVER (PARTITION BY r.firm_id ORDER BY r.days_reported DESC) AS rank_in_firm
FROM reported r
JOIN dedup d USING (firm_id, employee_id, country)
LEFT JOIN employees e ON e.employee_id = r.employee_id
WHERE r.days_reported >= 183
ORDER BY r.firm_id, rank_in_firm;
