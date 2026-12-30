"""Static status page generator (synthetic-monitoring workflow)."""
from __future__ import annotations

import json
from datetime import UTC, datetime

from triage_lab import monitoring, status_page

PROBE_OK = """check=health http=200 latency_ms=3.1 curl_exit=0 result=PASS
check=auth_token http=200 latency_ms=4.0 curl_exit=0 result=PASS
check=read_travel http=200 latency_ms=40.5 curl_exit=0 result=PASS
probe: all checks passed (http://127.0.0.1:8000)"""
PROBE_401 = PROBE_OK.replace("check=read_travel http=200 latency_ms=40.5 curl_exit=0 result=PASS",
                             "check=read_travel http=401 latency_ms=2.0 curl_exit=0 result=FAIL")
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _run(run_id: str, probe: str, statuses: list[int]) -> dict:
    recs = [{"ts": "2026-12-10T11:59:00.000Z", "status": s, "latency_ms": 5, "route": "/employees/{employee_id}",
             "error_code": "AUTH_INVALID_SCHEME" if s == 401 else None} for s in statuses]
    fresh = {"newest_load": "2026-12-10T11:00:00Z"}
    return status_page.make_run(run_id, f"2026-12-10T12:00:0{run_id}Z", status_page.parse_probe_lines(probe),
                                monitoring.slo_report(recs, now=NOW, fresh=fresh),
                                monitoring.evaluate_alerts(recs, now=NOW, fresh=fresh), faults="INC-001",
                                url=f"https://example.invalid/runs/{run_id}")


def test_parse_probe_lines():
    checks = status_page.parse_probe_lines(PROBE_401 + "\ncheck=read_travel http=0 latency_ms=0.0 curl_exit=0 "
                                           "result=FAIL reason=no_token")
    assert [c["name"] for c in checks] == ["health", "auth_token", "read_travel", "read_travel"]
    assert checks[2] == {"name": "read_travel", "http": 401, "latency_ms": 2.0, "curl_exit": 0, "ok": False}


def test_uptime_and_history_cap():
    hist = []
    for i, probe in enumerate([PROBE_OK, PROBE_401, PROBE_OK, PROBE_OK]):
        hist = status_page.append(hist, _run(str(i), probe, [200] * 30))
    up = {u["check"]: u for u in status_page.uptime(hist)}
    assert up["read_travel"]["uptime"] == 0.75 and up["read_travel"]["passed"] == 3
    assert up["health"]["uptime"] == 1.0 and up["read_travel"]["current"] is True
    hist = status_page.append(hist, _run("3", PROBE_OK, [200]))            # same run id replaces, not duplicates
    assert len(hist) == 4
    many = []
    for i in range(status_page.MAX_RUNS + 5):
        many = status_page.append(many, {**hist[0], "run_id": str(i)})
    assert len(many) == status_page.MAX_RUNS and many[-1]["run_id"] == str(status_page.MAX_RUNS + 4)


def test_render_sections_and_degraded_banner(tmp_path):
    hist = status_page.build(None, _run("1", PROBE_OK, [200] * 30), tmp_path / "site")
    hist = status_page.build(tmp_path / "site" / "history.json", _run("2", PROBE_401, [401] * 25 + [200] * 5),
                             tmp_path / "site", repo_url="https://example.invalid/repo")
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert len(hist) == 2 and len(json.loads((tmp_path / "site" / "history.json").read_text())) == 2
    for section in ('id="uptime"', 'id="slos"', 'id="alerts"', 'id="history"'):
        assert section in html
    assert "Degraded: api-401-spike" in html and "auth_failure_rate" in html
    assert "<script" not in html
    assert 'href="https://example.invalid/runs/2"' in html.replace("'", '"')


def test_render_escapes_and_handles_bad_history(tmp_path):
    bad = tmp_path / "history.json"
    bad.write_text("not json", encoding="utf-8")
    run = _run("1", PROBE_OK, [200] * 30)
    run["faults"] = "<script>alert(1)</script>"
    run["alert_details"] = [{"id": "x", "severity": "P1", "detail": "<b>", "runbook": ""}]
    hist = status_page.build(bad, run, tmp_path / "out")
    html = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert len(hist) == 1 and "<script>" not in html and "&lt;script&gt;" in html
    assert "All systems operational" in html or "Degraded" in html
    assert "No runs yet" in status_page.render([])


def test_deploy_and_evaluation_sections(tmp_path):
    from triage_lab import __main__ as cli
    canary = {"outcome": "promoted", "steps": [{"candidate": {"p95_ms": 210.5, "errors": 0}}]}
    drill = {"outcome": "rolled_back", "reason": "error rate 50.0% > 0.5%", "seconds": {"time_to_rollback": 4.2}}
    for name, obj in (("c", canary), ("d", drill), ("h", [_run("1", PROBE_OK, [200])]), ("e", [])):
        (tmp_path / f"{name}.json").write_text(json.dumps(obj), encoding="utf-8")
    p = {k: str(tmp_path / f"{k}.json") for k in "cdhe"}
    assert cli.main(["deploy-event", "--version", "3.0.0", "--canary", p["c"], "--drill", p["d"],
                     "--history-in", p["h"], "--events-in", p["e"],
                     "--at", "2026-12-30T10:00:00Z", "--out", str(tmp_path / "site")]) == 0
    page = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "rollback drill" in page and "4.2 s" in page and "p95 210.5 ms" in page
    events = json.loads((tmp_path / "site" / "events.json").read_text(encoding="utf-8"))
    assert [e["kind"] for e in events] == ["rollback drill", "deploy"]
    assert len(json.loads((tmp_path / "site" / "history.json").read_text(encoding="utf-8"))) == 1
    side = {"category_accuracy": 0.5, "macro_f1": 0.4, "escalation_precision": 0.7, "escalation_recall": None,
            "kb_grounding_rate": 0.9, "injection_pass_rate": 1.0, "median_latency_ms": 2.0, "avg_tokens": 0}
    page = status_page.render([_run("1", PROBE_OK, [200])], "", events,
                              {"tickets": 118, "model": "some:3b", "rules": side, "llm": side})
    assert "118 held-out synthetic tickets" in page and "some:3b" in page and "n/a" in page
