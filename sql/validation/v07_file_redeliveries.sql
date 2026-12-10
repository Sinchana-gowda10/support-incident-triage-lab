-- v07: batch files whose identical content (same SHA-256) was loaded more than once,
-- plus re-deliveries that the idempotent loader skipped. File-level INC-003 signal.
SELECT r.filename,
       r.sha256,
       r.load_count,
       r.skipped_count,
       r.first_delivery,
       r.last_delivery,
       r.rows_per_load,
       r.rows_per_load * r.load_count                                      AS rows_written,
       (SELECT COUNT(*) FROM travel_records t WHERE t.source_file = r.filename) AS rows_in_replica,
       CASE WHEN r.load_count > 1 THEN 'DUPLICATE_LOAD'
            ELSE 'REDELIVERY_SKIPPED' END                                    AS finding
FROM file_registry r
WHERE r.load_count > 1 OR r.skipped_count > 0
ORDER BY r.load_count DESC, r.filename;
