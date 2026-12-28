"""SLO math, error budgets, alert rules and the CloudWatch alarms behind them."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from triage_lab import aws, monitoring

LOGS = Path(__file__).resolve().parent.parent / "evidence" / "v2" / "request_logs"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def at(seconds_before: float) -> str:
    return (NOW - timedelta(seconds=seconds_before)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def rec(status=200, latency=10.0, route="/employees/{employee_id}", ago=30, code=None):
    return {"ts": at(ago), "status": status, "latency_ms": latency, "route": route, "error_code": code,
            "request_id": f"r{status}{ago}"}


def by_id(report: dict) -> dict:
    return {s["id"]: s for s in report["slos"]}


def test_percentile_nearest_rank():
    assert monitoring.percentile([], 95) is None
    assert monitoring.percentile([5.0], 95) == 5.0
    vals = list(range(1, 101))
    assert monitoring.percentile(vals, 95) == 95 and monitoring.percentile(vals, 50) == 50
    assert monitoring.percentile([1, 2, 3, 4, 100], 95) == 100


def test_status_selectors():
    assert monitoring.status_matches(503, ["5xx"]) and not monitoring.status_matches(404, ["5xx"])
    assert monitoring.status_matches(422, [422, "5xx"]) and not monitoring.status_matches(401, [422])


def test_error_budget_math():
    b = monitoring.error_budget(good=990, total=1000, target=0.995)
    assert b["sli"] == 0.99 and b["error_budget"] == pytest.approx(0.005)
    assert b["burn_rate"] == pytest.approx(2.0) and b["budget_remaining"] == pytest.approx(-1.0)
    assert monitoring.error_budget(1000, 1000, 0.995)["burn_rate"] == 0.0


def test_slo_report_pass_and_fail():
    healthy = [rec() for _ in range(100)] + [rec(route="/health") for _ in range(50)]
    rep = monitoring.slo_report(healthy, now=NOW, fresh={"newest_load": at(3600)})
    assert rep["requests_in_window"] == 100        # /health excluded
    assert rep["failed"] == 0 and rep["passed"] == 5
    bad = [rec() for _ in range(90)] + [rec(status=401, code="AUTH_INVALID_SCHEME") for _ in range(5)] + \
          [rec(status=500, code="INTERNAL_ERROR") for _ in range(5)]
    s = by_id(monitoring.slo_report(bad, now=NOW, fresh={"newest_load": at(30 * 3600)}))
    assert s["availability"]["status"] == "FAIL" and s["availability"]["sli"] == 0.95
    assert s["availability"]["burn_rate"] == pytest.approx(10.0)
    assert s["auth_failure_rate"]["status"] == "FAIL" and s["auth_failure_rate"]["bad"] == 5
    assert s["error_rate"]["bad"] == 5                         # 5xx counts, 401 does not
    assert s["data_freshness"]["status"] == "FAIL" and s["data_freshness"]["age_hours"] == 30.0


def test_latency_slo_and_window():
    recs = [rec(latency=100) for _ in range(94)] + [rec(latency=5000) for _ in range(6)]
    recs.append(rec(status=500, ago=2 * 3600))               # outside the 60-minute window
    s = by_id(monitoring.slo_report(recs, now=NOW, fresh={}))
    assert s["latency_p95"]["status"] == "FAIL" and s["latency_p95"]["p95_ms"] == 5000.0
    assert s["availability"]["status"] == "PASS" and s["availability"]["requests"] == 100
    assert s["data_freshness"]["status"] == "NO_DATA"
    assert monitoring.slo_report([], now=NOW, fresh={})["no_data"] == 5


def test_alert_rules_thresholds():
    recs = [rec(status=401, code="AUTH_INVALID_SCHEME") for _ in range(19)]
    res = monitoring.evaluate_alerts(recs, now=NOW, fresh={"newest_load": at(60)})
    assert res["firing"] == []
    res = monitoring.evaluate_alerts(recs + [rec(status=401, code="AUTH_INVALID_SCHEME")], now=NOW,
                                     fresh={"newest_load": at(60)})
    r401 = next(r for r in res["rules"] if r["id"] == "api-401-spike")
    assert res["firing"] == ["api-401-spike"] and r401["value"] == 20
    assert r401["by_error_code"] == {"AUTH_INVALID_SCHEME": 20}
    old = [rec(status=500, ago=600) for _ in range(10)]          # outside the 5-minute alert window
    assert "api-5xx-spike" not in monitoring.evaluate_alerts(old, now=NOW, fresh={"newest_load": at(60)})["firing"]
    fives = [rec(status=500, ago=10) for _ in range(5)]
    assert "api-5xx-spike" in monitoring.evaluate_alerts(fives, now=NOW, fresh={"newest_load": at(60)})["firing"]


def test_latency_and_stale_rules():
    slow = [rec(route="/employees/{employee_id}/travel", latency=3000) for _ in range(19)]
    fresh = {"newest_load": at(60)}
    assert monitoring.evaluate_alerts(slow, now=NOW, fresh=fresh)["firing"] == []   # below min_requests
    slow.append(rec(route="/employees/{employee_id}/travel", latency=3000))
    assert monitoring.evaluate_alerts(slow, now=NOW, fresh=fresh)["firing"] == ["api-p95-latency-high"]
    assert monitoring.evaluate_alerts([], now=NOW, fresh={"newest_load": at(27 * 3600)})["firing"] == ["data-stale"]
    assert monitoring.evaluate_alerts([], now=NOW, fresh={})["firing"] == ["data-stale"]   # never loaded


@pytest.mark.parametrize("instance,expected", [
    ("drill-INC-001-faulted", ["api-401-spike"]), ("drill-INC-001-fixed", []),
    ("drill-INC-006-faulted", ["api-p95-latency-high"]), ("drill-INC-006-fixed", []),
])
def test_rules_on_recorded_v1_drill_logs(instance, expected):
    recs = monitoring.read_logs([LOGS / f"api_{instance}.jsonl"])
    now = monitoring.parse_ts(recs[-1]["ts"])
    res = monitoring.evaluate_alerts(recs, now=now, fresh={"newest_load": recs[0]["ts"]})
    assert res["firing"] == expected


def test_read_logs_skips_torn_lines(tmp_path):
    p = tmp_path / "api_x.jsonl"
    p.write_text('{"ts": "2026-12-10T11:59:00Z", "status": 200, "route": "/a"}\n{"ts": "2026-12\n\n', encoding="utf-8")
    assert len(monitoring.read_logs([p])) == 1


def test_cloudwatch_filters_and_alarm_states(lab):
    from triage_lab import config
    created = monitoring.ensure_cloudwatch_alerting()
    assert "api-latency-ms" in created["metric_filters"]
    spec = monitoring.load_spec()
    alarms = {r["cloudwatch_alarm"] for r in spec["alerts"]}
    cw = aws.client("cloudwatch")
    have = {a["AlarmName"] for a in cw.describe_alarms()["MetricAlarms"]}
    assert alarms <= have
    filters = {f["filterName"] for f in aws.client("logs").describe_metric_filters(
        logGroupName=config.LOG_GROUP)["metricFilters"]}
    assert {"api-401-count", "api-5xx-count", "api-latency-ms"} <= filters
    recs = [rec(status=401) for _ in range(25)]
    res = monitoring.evaluate_alerts(recs, now=NOW, fresh={"newest_load": at(60)})
    states = {a["alarm"]: a["state"] for a in monitoring.apply_to_cloudwatch(res, 0.02)}
    assert states["triage-lab-Api401Count-high"] == "ALARM"
    assert states["triage-lab-Api5xxCount-high"] == "OK" and states["triage-lab-DataFreshnessHours-high"] == "OK"


def test_freshness_from_registry(lab):
    from triage_lab import config
    t = aws.table(config.FILE_REGISTRY_TABLE)
    t.put_item(Item={"sha256": "a", "status": "LOADED", "loaded_at": "2026-12-09T08:00:00+00:00",
                     "last_loaded_at": "2026-12-10T08:00:00+00:00"})
    t.put_item(Item={"sha256": "b", "status": "REJECTED", "loaded_at": "2026-12-10T11:00:00+00:00"})
    f = monitoring.freshness_from_registry()
    assert f["files_loaded"] == 1 and f["newest_load"] == "2026-12-10T08:00:00+00:00"
    assert monitoring.freshness_hours(f["newest_load"], NOW) == 4.0


def test_cli_slo_report_and_alerts(tmp_path, capsys):
    from triage_lab.__main__ import main
    src = LOGS / "api_drill-INC-001-faulted.jsonl"
    out = tmp_path / "slo.json"
    rc = main(["slo-report", "--now", "2026-12-10T12:09:00Z", "--newest-load", "2026-12-10T12:00:00Z",
               "--json", str(out), str(src)])
    assert rc == 0 and out.exists() and "auth_failure_rate    FAIL" in capsys.readouterr().out
    rc = main(["alerts", "--now", "2026-12-10T12:09:00Z", "--newest-load", "2026-12-10T12:00:00Z",
               "--fail-on-firing", str(src)])
    assert rc == 1 and "[FIRING] api-401-spike" in capsys.readouterr().out
