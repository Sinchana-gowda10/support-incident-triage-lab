-- v00: one-row data quality summary for the reporting replica (PostgreSQL).
-- Used by the drill runner before/after each change. Year under review: 2026.
WITH valid AS (
    SELECT t.*,
           LEAST(t.end_date, DATE '2026-12-31') - GREATEST(t.start_date, DATE '2026-01-01') + 1 AS days_2026
    FROM travel_records t
    WHERE t.end_date >= t.start_date
      AND t.end_date >= DATE '2026-01-01'
      AND t.start_date <= DATE '2026-12-31'
),
dupes AS (
    SELECT COUNT(*) AS extra_copies
    FROM (
        SELECT ROW_NUMBER() OVER (PARTITION BY employee_id, country, start_date, end_date
                                  ORDER BY loaded_at, record_id) AS rn
        FROM travel_records
    ) r
    WHERE rn > 1
),
naive_totals AS (          -- what the report computes from raw rows
    SELECT employee_id, country, SUM(days_2026) AS days
    FROM valid GROUP BY employee_id, country
),
dedup_totals AS (          -- same total counting each natural key once
    SELECT employee_id, country, SUM(days_2026) AS days
    FROM (SELECT DISTINCT employee_id, country, start_date, end_date, days_2026 FROM valid) d
    GROUP BY employee_id, country
),
overlap_check AS (
    SELECT COUNT(*) AS n
    FROM (
        SELECT start_date, end_date, country,
               LAG(start_date) OVER w AS prev_start,
               LAG(end_date)   OVER w AS prev_end,
               LAG(country)    OVER w AS prev_country
        FROM travel_records
        WHERE end_date >= start_date
        WINDOW w AS (PARTITION BY employee_id ORDER BY start_date, end_date, record_id)
    ) o
    WHERE start_date <= prev_end
      AND NOT (start_date = prev_start AND end_date = prev_end AND country = prev_country)
)
SELECT
    (SELECT COUNT(*) FROM travel_records)                                         AS travel_rows,
    (SELECT extra_copies FROM dupes)                                              AS duplicate_rows,
    (SELECT COUNT(*) FROM travel_records t
       LEFT JOIN employees e ON e.employee_id = t.employee_id
      WHERE e.employee_id IS NULL)                                                AS orphan_records,
    (SELECT n FROM overlap_check)                                                      AS overlapping_trips,
    (SELECT COUNT(*) FROM travel_records
      WHERE end_date < start_date OR end_date - start_date + 1 > 366)             AS invalid_trip_lengths,
    (SELECT COUNT(*) FROM naive_totals WHERE days >= 183)                         AS flags_183,
    (SELECT COUNT(*) FROM dedup_totals WHERE days >= 183)                         AS flags_183_dedup,
    (SELECT COUNT(*) FROM naive_totals n
       JOIN dedup_totals d USING (employee_id, country)
      WHERE n.days >= 183 AND d.days < 183)                                       AS false_flags_183,
    (SELECT COUNT(*) FROM travel_records t
       JOIN employees e ON e.employee_id = t.employee_id
      WHERE t.firm_id <> e.firm_id)                                               AS cross_firm_records;
