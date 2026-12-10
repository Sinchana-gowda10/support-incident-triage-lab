-- Athena DDL for raw SFTP batch files archived to S3 (reference only, see api_logs.sql).
CREATE EXTERNAL TABLE IF NOT EXISTS travel_raw (
    booking_ref  string,
    firm_id      string,
    employee_id  string,
    country      string,
    start_date   string,
    end_date     string,
    purpose      string
)
PARTITIONED BY (dt string)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
LOCATION 's3://triage-lab-data/raw/travel/'
TBLPROPERTIES ('skip.header.line.count'='1', 'projection.enabled'='true',
               'projection.dt.type'='date', 'projection.dt.format'='yyyy-MM-dd',
               'projection.dt.range'='2026-01-01,NOW',
               'storage.location.template'='s3://triage-lab-data/raw/travel/dt=${dt}/');
