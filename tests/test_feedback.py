"""Feedback synthesis (triage_lab/feedback.py): dataset, cleaning, clustering, incident links, trend."""
import json

import pandas as pd
import pytest

from triage_lab import feedback as fb


@pytest.fixture(scope="module")
def generated():
    return fb.generate()


@pytest.fixture(scope="module")
def result(generated):
    df, latent = generated
    return fb.analyze(df, latent=latent)


def test_dataset_shape_and_columns(generated):
    df, latent = generated
    assert len(df) == 150
    assert list(df.columns) == ["ticket_id", "date", "firm", "channel", "product_area", "severity", "text"]
    assert df.ticket_id.is_unique
    assert df.firm.nunique() == 3
    assert set(df.severity) <= {"Critical", "High", "Medium", "Low"}
    assert "theme" not in df.columns  # the latent label is never written to the CSV
    assert len(latent) == len(df)


def test_committed_csv_matches_generator(generated):
    on_disk = pd.read_csv(fb.CSV)
    pd.testing.assert_frame_equal(on_disk, generated[0], check_dtype=False)


@pytest.mark.parametrize("raw,expected", [
    ("Dates like 15-12-2026 FAIL!", "dates like dd mm yyyy fail"),
    ("See INC-004 and FB-0012 please", "see and please"),
    ("AUTH_INVALID_SCHEME   on   bearer", "auth invalid scheme on bearer"),
])
def test_clean(raw, expected):
    assert fb.clean(raw) == expected


def test_label_rules_whole_word_and_fallback():
    assert fb.label(["format", "partner", "date"]) == "Partner date format rejected (422)"   # 'format' is not 'form'
    assert fb.label(["submit", "button"]) == "Submit button does nothing"
    assert fb.label(["zebra", "quartz", "kiwi"]) == "Other: zebra, quartz, kiwi"


def test_purity_helper():
    assert fb.purity(["a", "a", "b", "b"], ["x", "x", "y", "x"]) == pytest.approx(0.75)


def test_themes_cover_every_ticket(result):
    assert sum(t["tickets"] for t in result["themes"]) == result["tickets"] == 150
    assert 6 <= len(result["themes"]) <= 10
    for t in result["themes"]:
        assert sum(t["weekly"].values()) == t["tickets"]
        assert t["before_incident_week"] + t["incident_week"] + t["after_incident_week"] == t["tickets"]
        assert 1 <= len(t["quotes"]) <= 3


def test_clustering_recovers_latent_themes(generated, result):
    df, latent = generated
    assigned = [result["assignments"][t] for t in df.ticket_id]
    assert fb.purity(assigned, latent) >= 0.75


def test_each_incident_linked_to_its_theme(result):
    top_link = {t["theme"]: t["related_incidents"][0]["incident"] for t in result["themes"] if t["related_incidents"]}
    assert top_link["Integration 401 / token rejected"] == "INC-001"
    assert top_link["Partner date format rejected (422)"] == "INC-002"
    assert top_link["Duplicate trips and false 183-day flags"] == "INC-003"
    assert top_link["Submit button does nothing"] == "INC-004"
    assert top_link["Other firms' data in reports"] == "INC-005"
    assert top_link["Slow travel history"] == "INC-006"
    assert set(top_link.values()) == set(fb.INCIDENTS)


def test_how_to_theme_has_no_incident(result):
    howto = next(t for t in result["themes"] if t["theme"].startswith("How-to"))
    assert howto["related_incidents"] == []
    assert not howto["incident_driven"]


def test_incident_week_spike(result):
    by = {t["theme"]: t for t in result["themes"]}
    assert by["Integration 401 / token rejected"]["incident_driven"]
    assert by["Integration 401 / token rejected"]["peak_week"] == "2026-12-07"
    assert not by["Feature requests (alerts, export, year)"]["incident_driven"]


def test_written_outputs_match_analysis(result):
    saved = json.loads(fb.OUT_JSON.read_text(encoding="utf-8"))
    assert [(t["theme"], t["tickets"]) for t in saved["themes"]] == [(t["theme"], t["tickets"]) for t in result["themes"]]
    md = fb.OUT_MD.read_text(encoding="utf-8")
    for t in result["themes"]:
        assert f"| {t['theme']} | {t['tickets']} |" in md
