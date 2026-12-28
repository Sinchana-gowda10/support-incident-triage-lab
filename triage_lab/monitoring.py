"""SLIs, SLOs, error budgets and alert rules computed from the JSON request logs.

Inputs
- request logs: logs/api_<instance>.jsonl (one JSON object per request, written by api_logging)
- data freshness: newest LOADED entry of the SFTP file registry (DynamoDB), or an explicit value

Definitions live in monitoring/slo.yaml. Percentiles use the nearest-rank method, the same
method as scripts/oncall/log_triage.sh, so the Bash and Python numbers agree.
"""
from __future__ import annotations

import json
import math
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from . import config

SLO_FILE = config.ROOT / "monitoring" / "slo.yaml"


# --------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------
def load_spec(path: Path = SLO_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def read_logs(paths: Iterable[Path]) -> list[dict]:
    records = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue          # a torn last line during rotation must not break the report
                if "ts" in rec and "status" in rec:
                    records.append(rec)
    records.sort(key=lambda r: r["ts"])
    return records


def log_files(log_dir: Path | None = None, instance: str | None = None) -> list[Path]:
    d = Path(log_dir or config.LOG_DIR)
    pattern = f"api_{instance}.jsonl" if instance else "api_*.jsonl"
    return sorted(d.glob(pattern))


def in_window(records: list[dict], now: datetime, minutes: float) -> list[dict]:
    start = now - timedelta(minutes=minutes)
    return [r for r in records if start <= parse_ts(r["ts"]) <= now]


# --------------------------------------------------------------------------
# math
# --------------------------------------------------------------------------
def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return float(ordered[rank - 1])


def status_matches(status: int, selectors: list) -> bool:
    for s in selectors:
        if isinstance(s, str) and s.endswith("xx"):
            if status // 100 == int(s[0]):
                return True
        elif int(s) == status:
            return True
    return False


def error_budget(good: int, total: int, target: float) -> dict:
    sli = good / total
    budget = 1 - target
    bad_share = 1 - sli
    burn = bad_share / budget if budget > 0 else (0.0 if bad_share == 0 else math.inf)
    return {"sli": round(sli, 6), "error_budget": round(budget, 6), "bad_share": round(bad_share, 6),
            "burn_rate": round(burn, 3), "budget_remaining": round(1 - burn, 3)}


def freshness_from_registry() -> dict:
    """Age of the newest successful SFTP load, from the DynamoDB file registry."""
    from . import aws
    items, kwargs = [], {}
    table = aws.table(config.FILE_REGISTRY_TABLE)
    while True:
        page = table.scan(**kwargs)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    loaded = [i.get("last_loaded_at") or i.get("loaded_at") for i in items if i.get("status") == "LOADED"]
    loaded = [x for x in loaded if x]
    return {"source": f"dynamodb:{config.FILE_REGISTRY_TABLE}", "files_loaded": len(loaded),
            "newest_load": max(loaded) if loaded else None}


def freshness_hours(newest_load: str | None, now: datetime) -> float | None:
    if not newest_load:
        return None
    return round((now - parse_ts(newest_load)).total_seconds() / 3600, 3)


# --------------------------------------------------------------------------
# SLO report
# --------------------------------------------------------------------------
def evaluate_slo(slo: dict, records: list[dict], fresh_hours: float | None) -> dict:
    out = {"id": slo["id"], "description": slo["description"], "kind": slo["kind"]}
    if slo["kind"] == "freshness":
        limit = slo["max_age_hours"]
        out.update(objective=f"newest load <= {limit} h old", age_hours=fresh_hours)
        out["status"] = "NO_DATA" if fresh_hours is None else ("PASS" if fresh_hours <= limit else "FAIL")
        if fresh_hours is not None:
            out["budget_remaining"] = round(1 - fresh_hours / limit, 3)
        return out
    total = len(records)
    out["requests"] = total
    if slo["kind"] == "ratio":
        bad = sum(1 for r in records if status_matches(int(r["status"]), slo["bad_status"]))
        out["objective"] = f">= {slo['target']:.1%} good"
    else:   # latency
        thr = slo["threshold_ms"]
        lat = [float(r.get("latency_ms") or 0) for r in records]
        bad = sum(1 for v in lat if v > thr)
        out["objective"] = f">= {slo['target']:.0%} of requests <= {thr} ms"
        out[f"p{slo['percentile']}_ms"] = percentile(lat, slo["percentile"])
    out["target"] = slo["target"]
    out["bad"] = bad
    if total == 0:
        out["status"] = "NO_DATA"
        return out
    out.update(error_budget(total - bad, total, slo["target"]))
    out["status"] = "PASS" if out["sli"] >= slo["target"] else "FAIL"
    return out


def slo_report(records: list[dict], now: datetime | None = None, fresh: dict | None = None,
               spec: dict | None = None) -> dict:
    spec = spec or load_spec()
    now = now or datetime.now(UTC)
    window = in_window(records, now, spec["window_minutes"])
    window = [r for r in window if r.get("route") not in set(spec.get("exclude_routes", []))]
    fresh = fresh or {}
    hours = freshness_hours(fresh.get("newest_load"), now)
    slos = [evaluate_slo(s, window, hours) for s in spec["slos"]]
    return {"service": spec["service"], "evaluated_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "window_minutes": spec["window_minutes"], "requests_in_window": len(window), "freshness": fresh,
            "slos": slos, "passed": sum(s["status"] == "PASS" for s in slos),
            "failed": sum(s["status"] == "FAIL" for s in slos),
            "no_data": sum(s["status"] == "NO_DATA" for s in slos)}


# --------------------------------------------------------------------------
# alert rules
# --------------------------------------------------------------------------
def evaluate_alert(rule: dict, records: list[dict], now: datetime, fresh_hours: float | None) -> dict:
    out = {"id": rule["id"], "description": rule["description"], "severity": rule["severity"],
           "threshold": rule["threshold"], "cloudwatch_alarm": rule["cloudwatch_alarm"], "runbook": rule["runbook"]}
    metric = rule["metric"]
    if metric == "freshness_hours":
        out["value"] = fresh_hours
        out["firing"] = fresh_hours is None or fresh_hours > rule["threshold"]
        out["detail"] = "no successful load found" if fresh_hours is None else f"newest load {fresh_hours} h old"
        return out
    window = in_window(records, now, rule["window_minutes"])
    if metric == "count":
        hits = [r for r in window if status_matches(int(r["status"]), rule["status"])]
        out["value"] = len(hits)
        out["firing"] = len(hits) >= rule["threshold"]
        codes: dict[str, int] = {}
        routes: dict[str, int] = {}
        for r in hits:
            codes[str(r.get("error_code"))] = codes.get(str(r.get("error_code")), 0) + 1
            routes[r.get("route", "?")] = routes.get(r.get("route", "?"), 0) + 1
        out["by_error_code"] = dict(sorted(codes.items(), key=lambda x: -x[1]))
        out["by_route"] = dict(sorted(routes.items(), key=lambda x: -x[1]))
        out["sample_request_ids"] = [r.get("request_id") for r in hits[:5]]
        out["detail"] = f"{len(hits)} matching responses in {rule['window_minutes']} min"
        return out
    if metric == "p95_latency_ms":
        sel = [r for r in window if str(r.get("route", "")).startswith(rule["route_prefix"])]
        p95 = percentile([float(r.get("latency_ms") or 0) for r in sel], 95)
        out["value"] = p95
        out["requests"] = len(sel)
        out["firing"] = len(sel) >= rule["min_requests"] and p95 is not None and p95 > rule["threshold"]
        slow = sorted(sel, key=lambda r: -float(r.get("latency_ms") or 0))[:5]
        out["sample_request_ids"] = [r.get("request_id") for r in slow]
        out["ddb_ops"] = sorted({str(r.get("ddb_op")) for r in sel if r.get("ddb_op")})
        out["detail"] = f"p95 {p95} ms over {len(sel)} requests in {rule['window_minutes']} min"
        return out
    raise ValueError(f"unknown alert metric {metric}")


def evaluate_alerts(records: list[dict], now: datetime | None = None, fresh: dict | None = None,
                    spec: dict | None = None) -> dict:
    spec = spec or load_spec()
    now = now or datetime.now(UTC)
    hours = freshness_hours((fresh or {}).get("newest_load"), now)
    excluded = set(spec.get("exclude_routes", []))
    traffic = [r for r in records if r.get("route") not in excluded]
    results = [evaluate_alert(rule, traffic, now, hours) for rule in spec["alerts"]]
    return {"evaluated_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "rules": results, "firing": [r["id"] for r in results if r["firing"]]}


# --------------------------------------------------------------------------
# CloudWatch (moto locally): metric filters + alarms matching the alert rules
# --------------------------------------------------------------------------
LATENCY_FILTER = ("api-latency-ms", "{ $.latency_ms = * }", "ApiLatencyMs", "$.latency_ms")


def ensure_cloudwatch_alerting(spec: dict | None = None) -> dict:
    """Create the metric filters and alarms behind every alert rule (idempotent)."""
    from . import aws, infra
    spec = spec or load_spec()
    created = infra.ensure_log_group()           # 401 / 5xx / 422 filters + the two count alarms
    logs, cw = aws.client("logs"), aws.client("cloudwatch")
    name, pattern, metric, value = LATENCY_FILTER
    logs.put_metric_filter(logGroupName=config.LOG_GROUP, filterName=name, filterPattern=pattern,
                           metricTransformations=[{"metricName": metric, "metricNamespace": "TriageLab/Api",
                                                   "metricValue": value}])
    created["metric_filters"].append(name)
    rules = {r["id"]: r for r in spec["alerts"]}
    cw.put_metric_alarm(AlarmName=rules["api-p95-latency-high"]["cloudwatch_alarm"], Namespace="TriageLab/Api",
                        MetricName=metric, ExtendedStatistic="p95", Period=300, EvaluationPeriods=1,
                        Threshold=float(rules["api-p95-latency-high"]["threshold"]),
                        ComparisonOperator="GreaterThanThreshold", TreatMissingData="notBreaching",
                        AlarmDescription=rules["api-p95-latency-high"]["description"])
    cw.put_metric_alarm(AlarmName=rules["data-stale"]["cloudwatch_alarm"], Namespace="TriageLab/Data",
                        MetricName="DataFreshnessHours", Statistic="Maximum", Period=3600, EvaluationPeriods=1,
                        Threshold=float(rules["data-stale"]["threshold"]),
                        ComparisonOperator="GreaterThanThreshold", TreatMissingData="breaching",
                        AlarmDescription=rules["data-stale"]["description"])
    created["alarms"] += [rules["api-p95-latency-high"]["cloudwatch_alarm"], rules["data-stale"]["cloudwatch_alarm"]]
    return created


def apply_to_cloudwatch(result: dict, fresh_hours: float | None) -> list[dict]:
    """Publish the freshness metric and set each alarm to the state the rule evaluation found.

    moto stores alarms but does not evaluate them, so the rule engine is the evaluator and the
    alarm state is written back with the evidence in StateReason (real CloudWatch would evaluate
    the same filters/alarms itself).
    """
    from . import aws
    cw = aws.client("cloudwatch")
    if fresh_hours is not None:
        cw.put_metric_data(Namespace="TriageLab/Data",
                           MetricData=[{"MetricName": "DataFreshnessHours", "Value": float(fresh_hours)}])
    for r in result["rules"]:
        cw.set_alarm_state(AlarmName=r["cloudwatch_alarm"], StateValue="ALARM" if r["firing"] else "OK",
                           StateReason=f"{r['id']}: {r.get('detail', '')}"[:1000])
    names = [r["cloudwatch_alarm"] for r in result["rules"]]
    alarms = cw.describe_alarms(AlarmNames=names)["MetricAlarms"]
    return [{"alarm": a["AlarmName"], "state": a["StateValue"]} for a in alarms]


# --------------------------------------------------------------------------
# text output
# --------------------------------------------------------------------------
def format_slo_table(rep: dict) -> str:
    lines = [f"SLO report for {rep['service']} at {rep['evaluated_at']} "
             f"(window {rep['window_minutes']} min, {rep['requests_in_window']} requests)",
             f"{'SLO':20} {'status':8} {'SLI':>9} {'target':>8} {'burn':>7}  objective"]
    for s in rep["slos"]:
        sli = s.get("sli")
        sli_txt = f"{sli:.4f}" if isinstance(sli, float) else (f"{s.get('age_hours')} h" if s["kind"] == "freshness"
                                                               else "-")
        target = f"{s['target']:.3f}" if "target" in s else "-"
        burn = f"{s['burn_rate']:.2f}" if "burn_rate" in s else "-"
        lines.append(f"{s['id']:20} {s['status']:8} {sli_txt:>9} {target:>8} {burn:>7}  {s['objective']}")
    lines.append(f"passed={rep['passed']} failed={rep['failed']} no_data={rep['no_data']}")
    return "\n".join(lines)


def format_alerts(res: dict) -> str:
    lines = [f"Alert evaluation at {res['evaluated_at']}"]
    for r in res["rules"]:
        lines.append(f"  [{'FIRING' if r['firing'] else 'ok':6}] {r['id']:22} {r['severity']}  {r.get('detail', '')}")
    lines.append("firing: " + (", ".join(res["firing"]) or "none"))
    return "\n".join(lines)
