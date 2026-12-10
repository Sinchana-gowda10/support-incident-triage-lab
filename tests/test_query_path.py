"""INC-006 regression: employee travel uses a GSI Query, never a table Scan."""
import json

from conftest import token_for
from triage_lab import config, repository


def test_fixed_path_uses_query(lab, monkeypatch):
    calls = []
    real_table = repository.aws.table

    def spy_table(name):
        t = real_table(name)

        class Spy:
            def __getattr__(self, attr):
                if attr in ("scan", "query"):
                    calls.append(attr)
                return getattr(t, attr)
        return Spy()

    monkeypatch.setattr(repository.aws, "table", spy_table)
    stats = {}
    items = repository.travel_for_employee("ALD", "E00001", stats)
    assert calls == ["query"]
    assert stats["ddb_op"] == "Query"
    assert stats["ddb_scanned"] == stats["ddb_returned"] == len(items) == 2


def test_query_is_tenant_scoped(lab):
    assert repository.travel_for_employee("BRM", "E00001") == []  # right employee, wrong firm


def test_inc006_fault_scans_whole_table(lab, monkeypatch):
    monkeypatch.setenv("INJECT_FAULTS", "INC-006")
    stats = {}
    items = repository.travel_for_employee("ALD", "E00001", stats)
    assert stats["ddb_op"] == "Scan" and len(items) == 2
    assert stats["ddb_scanned"] > 40  # every item in the table was read


def test_request_log_records_ddb_operation(client):
    tok = token_for(client, "ald-admin")
    r = client.get("/employees/E00001/travel", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and r.json()["days_by_country"]["SG"] == 199
    lines = (config.LOG_DIR / "api_main.jsonl").read_text().splitlines()
    rec = json.loads(lines[-1])
    assert rec["route"] == "/employees/{employee_id}/travel"
    assert rec["ddb_op"] == "Query" and rec["status"] == 200 and rec["request_id"]
    assert {"latency_ms", "firm_id", "error_code"} <= rec.keys()
