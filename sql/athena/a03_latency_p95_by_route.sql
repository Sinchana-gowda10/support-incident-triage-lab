-- a03 (Athena-style): server-side latency percentiles by route per API build.
SELECT instance,
       route,
       COUNT(*)                                 AS requests,
       ROUND(approx_percentile(latency_ms, 0.50), 1) AS p50_ms,
       ROUND(approx_percentile(latency_ms, 0.95), 1) AS p95_ms,
       ROUND(MAX(latency_ms), 1)                AS max_ms
FROM api_logs
WHERE status < 500
GROUP BY instance, route
HAVING COUNT(*) >= 5
ORDER BY p95_ms DESC;
