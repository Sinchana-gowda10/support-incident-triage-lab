"""User stories and RICE backlog (triage_lab/backlog.py)."""
import json

from triage_lab import backlog


def test_stories_have_format_criteria_and_rice():
    S = backlog.stories()
    assert 8 <= len(S) <= 10
    for s in S:
        assert s["story"].startswith("As a") and " I want " in s["story"] and " so that " in s["story"]
        assert s["ac"] and all(a.startswith("Given ") and ", when " in a and ", then " in a for a in s["ac"])
        assert s["rice"] == round(s["reach"] * s["impact"] * s["conf"] / s["effort"], 1)
        assert s["priority"] == ("P1" if s["rice"] >= 30 else "P2" if s["rice"] >= 15 else "P3")


def test_every_incident_has_a_story():
    assert {s["incident"] for s in backlog.stories() if s["incident"]} == {f"INC-00{i}" for i in range(1, 7)}


def test_committed_docs_are_up_to_date():
    S = backlog.stories()
    assert backlog.OUT_MD.read_text(encoding="utf-8") == backlog.write_md(S)
    assert json.loads(backlog.OUT_JSON.read_text(encoding="utf-8")) == json.loads(json.dumps(S))
