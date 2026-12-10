"""SQL validation + safe-fix scripts against a throwaway embedded PostgreSQL (pgserver)."""
import tempfile
from pathlib import Path

import pytest

from triage_lab import config, replica

pgserver = pytest.importorskip("pgserver")

VALIDATION = config.SQL_DIR / "validation"
FIXES = config.SQL_DIR / "fixes"

FIXTURE = """
INSERT INTO employees VALUES
 ('E1','ALD','A','IN','Audit','active'), ('E2','ALD','B','IN','Audit','active'),
 ('E3','BRM','C','GB','Sales','active'), ('E4','BRM','D','GB','Sales','active');
INSERT INTO travel_records (record_id, firm_id, employee_id, country, start_date, end_date, source_file, loaded_at) VALUES
 -- E1: 150 SG days + a 40-day trip loaded twice -> 230 reported / 190 dedup (true flag)
 ('r1','ALD','E1','SG','2026-01-01','2026-05-30','h', '2026-11-01'),
 ('r2','ALD','E1','SG','2026-07-01','2026-08-09','batch.csv','2026-12-09'),
 ('r2b','ALD','E1','SG','2026-07-01','2026-08-09','batch.csv','2026-12-10'),
 -- E2: 120 + 40 twice -> 200 reported but only 160 real days (FALSE flag)
 ('r3','ALD','E2','US','2026-01-01','2026-04-30','h', '2026-11-01'),
 ('r4','ALD','E2','US','2026-06-01','2026-07-10','batch.csv','2026-12-09'),
 ('r4b','ALD','E2','US','2026-06-01','2026-07-10','batch.csv','2026-12-10'),
 -- E3: overlap + invalid length
 ('r5','BRM','E3','JP','2026-03-01','2026-03-10','h','2026-11-01'),
 ('r6','BRM','E3','DE','2026-03-08','2026-03-12','h','2026-11-01'),
 ('r7','BRM','E3','FR','2026-04-10','2026-04-01','h','2026-11-01'),
 -- orphan + cross-firm tag
 ('r8','ALD','E99','SG','2026-02-01','2026-02-02','h','2026-11-01'),
 ('r9','ALD','E4','AU','2026-05-01','2026-05-02','h','2026-11-01');
INSERT INTO file_registry VALUES ('abc','batch.csv','2026-12-09','2026-12-10',2,2,0,'LOADED','2026-12-09','raw/x');
"""


@pytest.fixture(scope="module")
def dsn():
    tmp = Path(tempfile.mkdtemp(prefix="pgtest_"))
    srv = pgserver.get_server(tmp / "pg", cleanup_mode="delete")
    uri = srv.get_uri()
    yield uri
    srv.cleanup()


@pytest.fixture
def db(dsn):
    with replica.connect(dsn) as conn:
        conn.execute("DROP TABLE IF EXISTS employees, travel_records, file_registry, "
                     "backup_chg003_travel_records, quarantine_orphan_travel_records, "
                     "quarantine_invalid_trip_lengths")
        conn.execute(replica.SCHEMA)
        conn.execute(FIXTURE)
    return dsn


def test_summary_counts(db):
    s = replica.validation_summary(db)
    assert s == {"travel_rows": 11, "duplicate_rows": 2, "orphan_records": 1, "overlapping_trips": 1,
                 "invalid_trip_lengths": 1, "flags_183": 2, "flags_183_dedup": 1, "false_flags_183": 1,
                 "cross_firm_records": 1}


@pytest.mark.parametrize("name,expected", [
    ("v01_duplicate_travel_records.sql", 2), ("v02_orphan_travel_records.sql", 1),
    ("v03_overlapping_trips.sql", 1), ("v04_invalid_trip_lengths.sql", 1),
    ("v05_employees_183_days.sql", 2), ("v06_firm_isolation_check.sql", 1),
    ("v07_file_redeliveries.sql", 1),
])
def test_each_validation_query(db, name, expected):
    cols, rows = replica.run_file(VALIDATION / name, db)
    assert len(rows) == expected


def test_false_flag_identified(db):
    cols, rows = replica.run_file(VALIDATION / "v05_employees_183_days.sql", db)
    flags = {r[cols.index("employee_id")]: r[cols.index("false_flag")] for r in rows}
    assert flags == {"E1": False, "E2": True}


def test_f01_removes_duplicates_with_backup(db):
    rc, out = replica.run_psql_script(FIXES / "f01_inc003_remove_duplicate_travel.sql", db)
    assert rc == 0, out
    s = replica.validation_summary(db)
    assert s["duplicate_rows"] == 0 and s["false_flags_183"] == 0 and s["travel_rows"] == 9
    _, rows = replica.query("SELECT record_id FROM backup_chg003_travel_records ORDER BY 1", db)
    assert [r[0] for r in rows] == ["r2b", "r4b"]  # later copies removed, earliest kept
    rc, out = replica.run_psql_script(FIXES / "f01_inc003_remove_duplicate_travel.sql", db)
    assert rc == 0 and replica.validation_summary(db)["travel_rows"] == 9  # safe to re-run


def test_f02_and_f03_quarantine(db):
    assert replica.run_psql_script(FIXES / "f02_quarantine_orphan_travel_records.sql", db)[0] == 0
    assert replica.run_psql_script(FIXES / "f03_quarantine_invalid_trip_lengths.sql", db)[0] == 0
    s = replica.validation_summary(db)
    assert s["orphan_records"] == 0 and s["invalid_trip_lengths"] == 0
    _, rows = replica.query("SELECT COUNT(*) FROM quarantine_orphan_travel_records", db)
    assert rows[0][0] == 1
