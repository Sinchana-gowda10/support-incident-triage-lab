-- a06 (Athena-style): 422 validation errors by client and error code (integration breakages).
SELECT instance,
       client_id,
       error_code,
       COUNT(*) AS rejected_requests,
       MIN(ts)  AS first_seen,
       MAX(ts)  AS last_seen
FROM api_logs
WHERE status = 422
GROUP BY instance, client_id, error_code
ORDER BY rejected_requests DESC;
