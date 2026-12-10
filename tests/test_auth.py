"""INC-001 regression + general auth behaviour."""
import time

from conftest import token_for


def test_lowercase_bearer_scheme_accepted(client):  # INC-001 regression
    tok = token_for(client, "ald-admin")
    for scheme in ("Bearer", "bearer", "BEARER"):
        r = client.get("/employees/E00001", headers={"Authorization": f"{scheme} {tok}"})
        assert r.status_code == 200, scheme


def test_inc001_fault_reproduces_401(client, monkeypatch):
    tok = token_for(client, "ald-admin")
    monkeypatch.setenv("INJECT_FAULTS", "INC-001")
    r = client.get("/employees/E00001", headers={"Authorization": f"bearer {tok}"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_INVALID_SCHEME"


def test_missing_token(client):
    r = client.get("/employees/E00001")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_MISSING"
    assert r.headers["www-authenticate"] == "Bearer"


def test_wrong_scheme(client):
    tok = token_for(client, "ald-admin")
    r = client.get("/employees/E00001", headers={"Authorization": f"Basic {tok}"})
    assert r.json()["error"]["code"] == "AUTH_INVALID_SCHEME"


def test_tampered_token(client):
    tok = token_for(client, "ald-admin")
    r = client.get("/employees/E00001", headers={"Authorization": f"Bearer {tok}x"})
    assert r.json()["error"]["code"] == "AUTH_INVALID_TOKEN"


def test_expired_token(client, monkeypatch):
    tok = token_for(client, "ald-admin", expires_in=1)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 5)
    r = client.get("/employees/E00001", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_EXPIRED"


def test_wrong_client_secret(client):
    r = client.post("/auth/token", json={"client_id": "ald-admin", "client_secret": "nope"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_INVALID_CLIENT"
