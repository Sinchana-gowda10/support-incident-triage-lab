# RB-sftp-file-reprocess - Re-delivered, missing or failed SFTP batch files

Use when: upstream says "we re-sent yesterday's file", a batch is missing, or reports show doubled
days after a delivery. Related: INC-003, PRB-001, KB-003.

## Layout
| Location | Purpose |
|---|---|
| `sftp://127.0.0.1:3373/inbound/` | Upstream drops `travel_batch_YYYYMMDD.csv` |
| `data/sftp_root/processed/` | Loaded files (renamed `<name>.<delivery-date>.csv`) |
| `data/sftp_root/rejected/` | Re-deliveries skipped by the checksum registry |
| `s3://triage-lab-data/raw/travel/dt=<delivery date>/` | Immutable raw archive (Athena-style queries) |
| `s3://triage-lab-data/quarantine/travel/dt=.../` | Copies of skipped duplicates |
| DynamoDB `triage-lab-file-registry` | SHA-256 -> filename, load_count, skipped_count |

## 1. Was the file already loaded?
```sql
-- PostgreSQL replica
SELECT filename, load_count, skipped_count, first_delivery, last_delivery
FROM file_registry WHERE filename = 'travel_batch_20261208.csv';
```
`load_count > 1` = duplicate load (P1, go to step 4). `skipped_count > 0` = re-delivery correctly ignored.

Athena-style: `sql/athena/a04_duplicate_file_detection.sql` (same file under two `dt=` partitions).

## 2. Re-process a genuinely missing or failed file
1. Confirm with upstream the file name and expected row count.
2. Ask upstream to re-upload to `/inbound/` (or upload the S3 raw copy yourself with the SFTP client).
3. Run `python -m triage_lab ingest` (or `loader.process_inbound()`), then `python -m triage_lab sync`.
4. Check the loader result: `LOADED` with the expected `rows_loaded`, rejects in `s3://.../rejects/`.

## 3. A corrected file (same name, different content)
Different content = different SHA-256, so it loads. Rows with the same natural key
(employee, country, start, end) overwrite; changed dates create new rows - ask upstream whether the
old rows must be removed and raise a CHG for any delete.

## 4. Duplicate load happened (INC-003 pattern)
1. Pause the loader / ask upstream to hold deliveries. Raise P1, inform the client that 183-day flags
   may be wrong.
2. Quantify: `sql/validation/v01_duplicate_travel_records.sql`, `v05_employees_183_days.sql`
   (`false_flag = true` rows are the client-visible impact).
3. Fix data via change CHG-003 using `sql/fixes/f01_inc003_remove_duplicate_travel.sql`
   (see RB-safe-sql-production-fix) and clean the DynamoDB source with the same keep-earliest rule.
4. Validate: v00 `duplicate_rows = 0`, `false_flags_183 = 0`; re-delivery returns `SKIPPED_DUPLICATE`.
