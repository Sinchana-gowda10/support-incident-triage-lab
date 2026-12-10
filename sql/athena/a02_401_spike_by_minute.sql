-- a02 (Athena-style): 401 Unauthorized per minute and client - spots auth spikes after a deploy.
SELECT date_trunc('minute', from_iso8601_timestamp(ts)) AS minute_utc,
       instance,
       client_id,
       error_code,
       COUNT(*) AS unauthorized
FROM api_logs
WHERE status = 401
GROUP BY 1, 2, 3, 4
ORDER BY minute_utc, unauthorized DESC;
