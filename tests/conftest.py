"""Shared fixtures: moto in-process AWS mocks, a FastAPI test client, small seed data."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from triage_lab import aws, config, infra  # noqa: E402

EMPLOYEES = [
    {"employee_id": "E00001", "firm_id": "ALD", "full_name": "Test One", "home_country": "IN",
     "department": "Audit", "status": "active"},
    {"employee_id": "E00002", "firm_id": "BRM", "full_name": "Test Two", "home_country": "GB",
     "department": "Sales", "status": "active"},
    {"employee_id": "E00003", "firm_id": "ALD", "full_name": "Test Three", "home_country": "DE",
     "department": "Delivery", "status": "active"},
]


def travel_item(record_id, firm, emp, country, start, end):
    return {"record_id": record_id, "firm_id": firm, "employee_id": emp, "firm_employee": f"{firm}#{emp}",
            "country": country, "start_date": start, "end_date": end, "purpose": "test", "source": "test",
            "source_file": "", "loaded_at": "2026-11-01T00:00:00+00:00"}


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """Isolated AWS (moto mock_aws, no endpoint override) + temp dirs."""
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("INJECT_FAULTS", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("LOG_TO_CLOUDWATCH", "0")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "SFTP_ROOT", tmp_path / "sftp")
    with mock_aws():
        aws.reset()
        infra.bootstrap()
        with aws.table(config.EMPLOYEES_TABLE).batch_writer() as bw:
            for e in EMPLOYEES:
                bw.put_item(Item=e)
        with aws.table(config.TRAVEL_TABLE).batch_writer() as bw:
            bw.put_item(Item=travel_item("TR-a1", "ALD", "E00001", "SG", "2026-01-05", "2026-04-30"))  # 116 d
            bw.put_item(Item=travel_item("TR-a2", "ALD", "E00001", "SG", "2026-05-10", "2026-07-31"))  # 83 d
            bw.put_item(Item=travel_item("TR-a3", "ALD", "E00003", "US", "2026-02-01", "2026-02-10"))
            bw.put_item(Item=travel_item("TR-b1", "BRM", "E00002", "JP", "2026-01-01", "2026-07-15"))  # 196 d
            for i in range(40):  # filler so a Scan reads clearly more than a Query
                bw.put_item(Item=travel_item(f"TR-f{i}", "BRM", "E00002", "FR", f"2026-08-{(i % 28) + 1:02d}",
                                             f"2026-08-{(i % 28) + 1:02d}"))
        yield tmp_path
    aws.reset()


@pytest.fixture
def client(lab):
    from fastapi.testclient import TestClient

    from triage_lab.api import app

    with TestClient(app) as c:
        yield c


def token_for(client, client_id: str, **extra) -> str:
    secret = config.CLIENTS[client_id][0]
    r = client.post("/auth/token", json={"client_id": client_id, "client_secret": secret, **extra})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]
