-- a01 (Athena-style / Presto SQL): 4xx/5xx errors by route, status and error code per API build.
SELECT instance,
       route,
       status,
       error_code,
       COUNT(*) AS requests
FROM api_logs
WHERE status >= 400
GROUP BY instance, route, status, error_code
ORDER BY requests DESC, instance, route;
