"""INC-005 regression: tenant filter + least-privilege role check on reports."""
from conftest import token_for


def _report(client, tok, **params):
    return client.get("/reports/days-in-country", params={"min_days": 0, **params},
                      headers={"Authorization": f"Bearer {tok}"})


def test_admin_cannot_request_other_firm(client):
    r = _report(client, token_for(client, "ald-admin"), firm="BRM")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN_TENANT"
    assert "rows" not in r.json()


def test_viewer_cannot_run_report(client):
    r = _report(client, token_for(client, "ald-viewer"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN_ROLE"


def test_own_firm_report_only_contains_own_rows(client):
    r = _report(client, token_for(client, "ald-admin"))
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert rows and {row["firm_id"] for row in rows} == {"ALD"}
    sg = next(row for row in rows if row["employee_id"] == "E00001" and row["country"] == "SG")
    assert sg["days"] == 116 + 83 and sg["flag_183"] is True


def test_inc005_fault_leaks_other_firm(client, monkeypatch):
    tok = token_for(client, "ald-viewer")
    monkeypatch.setenv("INJECT_FAULTS", "INC-005")
    r = _report(client, tok, firm="BRM")
    assert r.status_code == 200
    assert {row["firm_id"] for row in r.json()["rows"]} == {"BRM"}  # the exposure being reproduced


def test_employee_of_other_firm_is_404(client):
    r = client.get("/employees/E00002", headers={"Authorization": f"Bearer {token_for(client, 'ald-admin')}"})
    assert r.status_code == 404


def test_viewer_cannot_create_travel(client):
    r = client.post("/travel", headers={"Authorization": f"Bearer {token_for(client, 'ald-viewer')}"},
                    json={"employee_id": "E00001", "country": "SG", "start_date": "2026-12-01",
                          "end_date": "2026-12-02"})
    assert r.status_code == 403
