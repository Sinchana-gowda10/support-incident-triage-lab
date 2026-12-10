"""INC-002 regression: partner DD-MM-YYYY dates are normalised to ISO 8601."""
from datetime import date

import pytest

from conftest import token_for
from triage_lab.dates import parse_travel_date
from triage_lab.errors import ApiError


def test_iso_date():
    assert parse_travel_date("2026-12-05", "start_date") == date(2026, 12, 5)


def test_partner_dmy_date_normalised():
    assert parse_travel_date("05-12-2026", "start_date") == date(2026, 12, 5)


@pytest.mark.parametrize("bad", ["2026-13-45", "31-02-2026", "12/05/2026", "", "tomorrow"])
def test_invalid_dates_rejected(bad):
    with pytest.raises(ApiError) as exc:
        parse_travel_date(bad, "start_date")
    assert exc.value.status == 422 and exc.value.error_code == "VALIDATION_DATE_FORMAT"


def test_inc002_fault_rejects_partner_format(monkeypatch):
    monkeypatch.setenv("INJECT_FAULTS", "INC-002")
    with pytest.raises(ApiError):
        parse_travel_date("05-12-2026", "start_date")


def test_post_travel_with_partner_dates(client):
    tok = token_for(client, "ald-admin")
    r = client.post("/travel", headers={"Authorization": f"Bearer {tok}"},
                    json={"employee_id": "E00001", "country": "DE", "start_date": "26-12-2026",
                          "end_date": "27-12-2026"})
    assert r.status_code == 201, r.text
    assert (r.json()["start_date"], r.json()["end_date"]) == ("2026-12-26", "2026-12-27")


def test_post_travel_end_before_start(client):
    tok = token_for(client, "ald-admin")
    r = client.post("/travel", headers={"Authorization": f"Bearer {tok}"},
                    json={"employee_id": "E00001", "country": "DE", "start_date": "2026-12-27",
                          "end_date": "2026-12-20"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_TRIP_LENGTH"


def test_post_travel_is_idempotent_by_natural_key(client):
    tok = token_for(client, "ald-admin")
    body = {"employee_id": "E00001", "country": "NL", "start_date": "2026-12-28", "end_date": "2026-12-29"}
    ids = {client.post("/travel", headers={"Authorization": f"Bearer {tok}"}, json=body).json()["record_id"]
           for _ in range(3)}
    assert len(ids) == 1
