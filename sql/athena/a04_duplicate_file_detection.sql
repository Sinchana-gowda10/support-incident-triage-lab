-- a04 (Athena-style): the same batch file archived under more than one S3 path/partition.
-- "$path" is the Athena pseudo-column holding each row's source object.
WITH files AS (
    SELECT regexp_extract("$path", '[^/]+$') AS file_name,
           "$path"                           AS s3_path,
           dt                                AS delivery_dt,
           COUNT(*)                          AS row_count
    FROM travel_raw
    GROUP BY 1, 2, 3
)
SELECT file_name,
       COUNT(*)          AS deliveries,
       MIN(delivery_dt)  AS first_delivery_dt,
       MAX(delivery_dt)  AS last_delivery_dt,
       SUM(row_count)    AS rows_across_deliveries,
       MIN(row_count)    AS rows_per_file
FROM files
GROUP BY file_name
HAVING COUNT(*) > 1
ORDER BY deliveries DESC, file_name;
