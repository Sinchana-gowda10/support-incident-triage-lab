-- Athena DDL for the API logs exported to S3 (reference only: the lab runs the same
-- queries locally in DuckDB; real Athena would use this table definition).
CREATE EXTERNAL TABLE IF NOT EXISTS api_logs (
    ts            string,
    level         string,
    request_id    string,
    method        string,
    route         string,
    status        int,
    latency_ms    double,
    firm_id       string,
    client_id     string,
    error_code    string,
    instance      string,
    ddb_op        string,
    ddb_scanned   int
)
PARTITIONED BY (dt string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://triage-lab-data/logs/api/'
TBLPROPERTIES ('projection.enabled'='true', 'projection.dt.type'='date',
               'projection.dt.format'='yyyy-MM-dd', 'projection.dt.range'='2026-01-01,NOW',
               'storage.location.template'='s3://triage-lab-data/logs/api/dt=${dt}/');
