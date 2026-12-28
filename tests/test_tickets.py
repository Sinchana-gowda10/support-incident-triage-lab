"""Ticket intake, auto-triage, lifecycle, SLA clock and escalation records."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from triage_lab.tickets import escalation, sla, store, triage

MON_10_IST = datetime(2026, 12, 14, 4, 30, tzinfo=UTC)    # Monday 10:00 IST
FRI_19_IST = datetime(2026, 12, 18, 13, 30, tzinfo=UTC)   # Friday 19:00 IST


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKETS_DB", str(tmp_path / "tickets.db"))
    monkeypatch.setenv("ESCALATION_DIR", str(tmp_path / "esc"))
    c = store.connect()
    yield c
    c.close()


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text,category,priority,kb", [
    ("Our HR integration gets 401 Unauthorized even though the token was just issued.", "auth", "P2", "KB-001"),
    ("Partner feed travel records are rejected with 422, dates are in DD-MM-YYYY format.", "dates", "P2", "KB-002"),
    ("Duplicate travel records after the SFTP re-delivery created a false 183-day flag.", "dupes", "P1", "KB-003"),
    ("The submit button on the web page is dead, no message appears when I click it.", "submit", "P3", "KB-004"),
    ("Our report export shows employees from another company", "exposure", "P1", "KB-005"),
    ("Employee travel history takes several seconds to load.", "slow", "P3", "KB-006"),
    ("Which date format should we use for start date and end date?", "howto", "P4", None),
    ("Please add an alert before an employee reaches 183 days in a country.", "feature", "P4", None),
    ("The invoice PDF has a typo in the footer", "other", "P3", None),
])
def test_classify(text, category, priority, kb):
    t = triage.classify(text)
    assert (t.category, t.priority, t.kb_id) == (category, priority, kb)
    assert t.owner_team


def test_question_with_failure_signal_is_not_howto():
    assert triage.classify("Why does the date 03-11-2026 fail validation? The partner feed always used "
                           "day-month-year.").category == "dates"


def test_first_response_uses_only_public_kb_sections():
    t = triage.classify("Integration calls fail with AUTH_INVALID_SCHEME, the bearer token works in Postman.")
    body = triage.first_response(t, "Brightmoor Engineering", "every 2 h")
    assert "KB-001" in body and "/ui/help/KB-001" in body and "every 2 h" in body
    assert "Tier 1" not in body and "runbook" not in body.lower() and "route to" not in body


# --------------------------------------------------------------------------
# SLA clock
# --------------------------------------------------------------------------
def test_business_hours_clock():
    assert sla.add_business_time(MON_10_IST, timedelta(hours=8)) == MON_10_IST + timedelta(hours=8)
    # Friday 19:00 IST + 8 business hours -> 1 h on Friday, 7 h on Monday -> Monday 15:00 IST
    assert sla.add_business_time(FRI_19_IST, timedelta(hours=8)) == datetime(2026, 12, 21, 9, 30, tzinfo=UTC)
    # Saturday start -> clock starts Monday 08:00 IST
    sat = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
    assert sla.add_business_time(sat, timedelta(minutes=30)) == datetime(2026, 12, 21, 3, 0, tzinfo=UTC)
    assert sla.business_time_between(FRI_19_IST, datetime(2026, 12, 21, 9, 30, tzinfo=UTC)) == timedelta(hours=8)


def test_due_times_follow_policy():
    ack, res = sla.due("P1", FRI_19_IST)          # 24x7 wall clock
    assert ack - FRI_19_IST == timedelta(minutes=15) and res - FRI_19_IST == timedelta(hours=4)
    ack, res = sla.due("P4", MON_10_IST)          # 1 / 10 business days of 12 h
    assert ack == datetime(2026, 12, 15, 4, 30, tzinfo=UTC)
    assert sla.business_time_between(MON_10_IST, res) == timedelta(hours=120)


# --------------------------------------------------------------------------
# lifecycle
# --------------------------------------------------------------------------
def test_lifecycle_and_timestamps(conn):
    t = store.add(conn, "Employee travel history takes several seconds to load.", firm="ALD", now=MON_10_IST)
    assert t["id"] == "TKT-0001" and t["status"] == "NEW"
    t = store.auto_triage(conn, t["id"], MON_10_IST + timedelta(minutes=1))
    assert (t["status"], t["priority"], t["kb_id"]) == ("TRIAGED", "P3", "KB-006")
    assert t["first_response_at"] == "2026-12-14T04:31:00Z"       # KB-matched -> auto-acknowledged
    t = store.start(conn, t["id"], MON_10_IST + timedelta(minutes=5))
    t = store.resolve(conn, t["id"], "Fixed by CHG-006", MON_10_IST + timedelta(hours=1))
    assert t["status"] == "RESOLVED" and t["resolved_at"] == "2026-12-14T05:30:00Z"
    events = [r["to_status"] for r in conn.execute("SELECT to_status FROM ticket_events ORDER BY id")]
    assert events == ["NEW", "TRIAGED", "IN_PROGRESS", "RESOLVED"]
    with pytest.raises(store.LifecycleError):
        store.start(conn, t["id"])
    assert store.sla_status(t, MON_10_IST + timedelta(days=30)) == {"ack": "met", "resolution": "met"}


def test_invalid_transitions_and_empty_text(conn):
    t = store.add(conn, "Something odd", now=MON_10_IST)
    with pytest.raises(store.LifecycleError):
        store.start(conn, t["id"])                    # NEW -> IN_PROGRESS skips triage
    with pytest.raises(ValueError):
        store.add(conn, "   ")
    with pytest.raises(KeyError):
        store.get(conn, "TKT-9999")


def test_sla_status_pending_at_risk_breached(conn):
    t = store.add(conn, "Please allow filtering the report by department.", now=MON_10_IST)
    t = store.auto_triage(conn, t["id"], MON_10_IST)
    assert t["priority"] == "P4" and t["first_response_at"] is None          # feature: waits for an analyst
    assert store.sla_status(t, MON_10_IST + timedelta(hours=1)) == {"ack": "pending", "resolution": "within"}
    s = store.sla_status(t, MON_10_IST + timedelta(days=12))
    assert s["ack"] == "breached" and s["resolution"] == "at_risk"
    assert store.sla_status(t, MON_10_IST + timedelta(days=30))["resolution"] == "breached"


def test_ingest_feedback_accuracy_and_reports(conn):
    res = store.ingest_feedback(conn)
    assert res["added"] == 150 and store.ingest_feedback(conn)["skipped_existing"] == 150
    acc = store.accuracy(conn)
    assert acc["tickets"] == 150
    assert acc["category_accuracy"] >= 0.9 and acc["priority_accuracy"] >= 0.9
    assert acc["kb_match_precision"] >= 0.95 and acc["kb_matched_share"] > 0.5
    q = store.queue(conn)
    assert len(q) == 150 and q[0]["priority"] == "P1" and q[-1]["priority"] == "P4"
    rep = store.sla_report(conn)
    assert rep["tickets"] == 150 and sum(rep["ack"].values()) == 150 and rep["by_status"] == {"TRIAGED": 150}


def test_escalation_record(conn, tmp_path):
    t = store.add(conn, "Security concern: the report lists another firm's employees and their travel.",
                  firm="Aldervale Consulting", now=MON_10_IST)
    out = escalation.escalate(conn, t["id"], "Confirm tenant isolation and contain within 1 h.",
                              now=MON_10_IST + timedelta(minutes=3))
    assert out["status"] == "ESCALATED" and out["escalation_ref"] == "ADO-TKT-0001"
    text = (tmp_path / "esc" / "ADO-TKT-0001.md").read_text(encoding="utf-8")
    for field in ("| Work item type | Bug |", "| Title | [SEC][P1]", "| Severity | 1 - Critical |",
                  "| Linked | TKT-0001, INC-005, KB-005 |", "## Symptom as reported", "## Timeline",
                  "## What was tried", "## The ask", "Confirm tenant isolation"):
        assert field in text
    assert store.get(conn, t["id"])["escalated_at"] == "2026-12-14T04:33:00Z"


def test_tickets_cli(tmp_path, monkeypatch, capsys):
    from triage_lab.__main__ import main
    monkeypatch.setenv("TICKETS_DB", str(tmp_path / "cli.db"))
    monkeypatch.setenv("ESCALATION_DIR", str(tmp_path / "esc"))
    assert main(["tickets", "new", "--firm", "BRM", "--text", "Token is valid but the API says unauthorized 401"]) == 0
    out = capsys.readouterr().out
    assert "TKT-0001 TRIAGED P2 auth kb=KB-001" in out and "Hello BRM team" in out
    assert main(["tickets", "queue"]) == 0 and "TKT-0001" in capsys.readouterr().out
    assert main(["tickets", "escalate", "TKT-0001"]) == 0
    assert main(["tickets", "start", "TKT-0001"]) == 2           # ESCALATED -> IN_PROGRESS not allowed
    assert main(["tickets", "sla-report", "--json", str(tmp_path / "sla.json")]) == 0
    assert (tmp_path / "sla.json").exists()
