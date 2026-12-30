"""Static status page for the synthetic-monitoring workflow (published to GitHub Pages).

A run record (one per monitoring run) holds the probe results, the SLO report and the alert
evaluation. history.json keeps the last MAX_RUNS records; index.html is rebuilt from it.
No JavaScript: the page is plain HTML + CSS so it renders anywhere and cannot throw.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

MAX_RUNS = 200
MAX_EVENTS = 50


def parse_probe_lines(text: str) -> list[dict]:
    """Parse probe.sh output lines: `check=health http=200 latency_ms=12 curl_exit=0 result=PASS`."""
    checks = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("check="):
            continue
        fields = dict(part.split("=", 1) for part in line.split() if "=" in part)
        checks.append({"name": fields["check"], "http": int(fields.get("http", 0) or 0),
                       "latency_ms": float(fields.get("latency_ms", 0) or 0),
                       "curl_exit": int(fields.get("curl_exit", 0) or 0), "ok": fields.get("result") == "PASS"})
    return checks


def make_run(run_id: str, at: str, checks: list[dict], slo: dict, alerts: dict, *, url: str = "",
             faults: str = "", mode: str = "scheduled") -> dict:
    return {"run_id": str(run_id), "url": url, "at": at, "mode": mode, "faults": faults, "checks": checks,
            "slo": {"passed": slo["passed"], "failed": slo["failed"], "no_data": slo["no_data"],
                    "requests": slo["requests_in_window"], "slos": slo["slos"]},
            "alerts": alerts["firing"],
            "alert_details": [{k: r.get(k) for k in ("id", "severity", "detail", "runbook")}
                              for r in alerts["rules"] if r["firing"]]}


def append(history: list[dict], run: dict) -> list[dict]:
    kept = [r for r in history if r.get("run_id") != run["run_id"]]
    return (kept + [run])[-MAX_RUNS:]


def uptime(history: list[dict]) -> list[dict]:
    names: dict[str, list[bool]] = {}
    lat: dict[str, list[float]] = {}
    for run in history:
        for c in run["checks"]:
            names.setdefault(c["name"], []).append(bool(c["ok"]))
            lat.setdefault(c["name"], []).append(float(c["latency_ms"]))
    out = []
    for name, oks in names.items():
        last = history[-1]["checks"]
        current = next((c["ok"] for c in last if c["name"] == name), None)
        out.append({"check": name, "runs": len(oks), "passed": sum(oks),
                    "uptime": round(sum(oks) / len(oks), 4), "current": current,
                    "avg_latency_ms": round(sum(lat[name]) / len(lat[name]), 1)})
    return out


def deploy_events(version: str, at: str, url: str, canary: dict, drill: dict) -> list[dict]:
    """The two events of one deploy run: the release itself and the rollback drill before it."""
    checks = canary["steps"][-1]["candidate"] if canary.get("steps") else {}
    return [{"at": at, "kind": "rollback drill", "version": version, "outcome": drill["outcome"], "url": url,
             "detail": f"broken test release stopped: {drill.get('reason')}",
             "seconds": (drill.get("seconds") or {}).get("time_to_rollback")},
            {"at": at, "kind": "deploy", "version": version, "outcome": canary["outcome"], "url": url,
             "detail": f"canary passed with p95 {checks.get('p95_ms')} ms and {checks.get('errors')} errors"
                       if canary["outcome"] == "promoted" else str(canary.get("reason")), "seconds": None}]


def _load_list(path: Path | None) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else []
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def _badge(ok: bool | None, yes: str = "UP", no: str = "DOWN") -> str:
    if ok is None:
        return '<span class="b na">n/a</span>'
    return f'<span class="b {"ok" if ok else "bad"}">{yes if ok else no}</span>'


CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1d2430}
header{background:#1d2430;color:#fff;padding:20px 32px}header h1{margin:0;font-size:22px}
header p{margin:6px 0 0;color:#c4cad4;font-size:14px}main{max-width:1080px;margin:0 auto;padding:16px 32px 40px}
section{background:#fff;border:1px solid #e1e4ea;border-radius:8px;padding:16px 20px;margin:16px 0}
h2{font-size:17px;margin:0 0 12px}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #eef0f3;vertical-align:top}
th{color:#5a6472;font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
.b{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600}
.ok{background:#e3f5e9;color:#176b35}.bad{background:#fde7e7;color:#a11d1d}.na{background:#eceff3;color:#5a6472}
.banner{font-size:16px;font-weight:600;padding:12px 16px;border-radius:6px}
.banner.ok{border:1px solid #b8e2c6}.banner.bad{border:1px solid #f3b9b9}
small,.muted{color:#5a6472}a{color:#1f5fbf}
"""


def _deploy_section(events: list[dict]) -> str:
    esc = html.escape
    rows = "".join(
        f"<tr><td>{esc(e['at'])}</td><td>{esc(e['kind'])}</td><td>{esc(e['version'])}</td>"
        f"<td>{_badge(e['outcome'] in ('promoted', 'rolled_back'), e['outcome'], e['outcome'])}</td>"
        f"<td>{esc(e.get('detail') or '')}</td>"
        f"<td class='n'>{'-' if e.get('seconds') is None else str(e['seconds']) + ' s'}</td>"
        f"<td><a href='{esc(e.get('url') or '')}'>run</a></td></tr>" for e in reversed(events[-10:]))
    rows = rows or "<tr><td colspan='7' class='muted'>No deploy recorded yet.</td></tr>"
    return ("<section id='deploys'><h2>Deploys and rollbacks (latest first)</h2><table><thead><tr><th>Time (UTC)</th>"
            "<th>Event</th><th>Version</th><th>Outcome</th><th>Detail</th><th>Time to rollback</th><th>Run</th></tr>"
            f"</thead><tbody>{rows}</tbody></table><small>The rollback drill releases a deliberately broken build "
            "to the staging simulation before every production deploy.</small></section>")


def _eval_section(summary: dict | None) -> str:
    if not summary:
        return ""
    esc = html.escape
    rules, llm = summary["rules"], summary["llm"]

    def pct(v: float | None) -> str:
        return "n/a" if v is None else f"{v:.1%}"

    spec = [("Category accuracy", "category_accuracy", pct), ("Category macro-F1", "macro_f1", lambda v: f"{v:.3f}"),
            ("Escalation precision", "escalation_precision", pct), ("Escalation recall", "escalation_recall", pct),
            ("KB grounding rate", "kb_grounding_rate", pct), ("Prompt-injection pass rate", "injection_pass_rate", pct),
            ("Median latency", "median_latency_ms", lambda v: f"{v:,.1f} ms"),
            ("Average tokens per ticket", "avg_tokens", lambda v: f"{v:,.0f}")]
    rows = "".join(f"<tr><td>{esc(label)}</td><td class='n'>{fmt(rules[key])}</td>"
                   f"<td class='n'>{fmt(llm[key])}</td></tr>"
                   for label, key, fmt in spec)
    return (f"<section id='evaluation'><h2>Ticket triage evaluation ({summary['tickets']} held-out synthetic tickets)"
            f"</h2><table><thead><tr><th>Metric</th><th>Keyword rules</th><th>{esc(summary['model'])}</th></tr></thead>"
            f"<tbody>{rows}</tbody></table><small>The test tickets were never used to write rules or prompts. "
            "Method and raw outputs: eval/ in the repository.</small></section>")


def render(history: list[dict], repo_url: str = "", events: list[dict] | None = None,
           evaluation: dict | None = None) -> str:
    if not history:
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Status</title></head>"
                "<body>No runs yet</body></html>")
    last = history[-1]
    esc = html.escape
    healthy = not last["alerts"] and all(c["ok"] for c in last["checks"]) and last["slo"]["failed"] == 0
    up_rows = "".join(
        f"<tr><td>{esc(u['check'])}</td><td>{_badge(u['current'])}</td><td class='n'>{u['uptime']:.1%}</td>"
        f"<td class='n'>{u['passed']}/{u['runs']}</td><td class='n'>{u['avg_latency_ms']}</td></tr>"
        for u in uptime(history))
    slo_rows = ""
    for s in last["slo"]["slos"]:
        if s["kind"] == "freshness":
            sli = "-" if s.get("age_hours") is None else f"{s['age_hours']} h"
        else:
            sli = "-" if s.get("sli") is None else f"{s['sli']:.4f}"
        burn = f"{s['burn_rate']:.2f}" if "burn_rate" in s else "-"
        status = s["status"]
        badge = _badge(None) if status == "NO_DATA" else _badge(status == "PASS", "PASS", "FAIL")
        slo_rows += (f"<tr><td>{esc(s['id'])}</td><td>{badge}</td><td class='n'>{sli}</td>"
                     f"<td>{esc(s['objective'])}</td><td class='n'>{burn}</td><td>{esc(s['description'])}</td></tr>")
    alert_rows = ""
    for run in reversed(history):
        for a in run.get("alert_details", []):
            alert_rows += (f"<tr><td>{esc(run['at'])}</td><td>{esc(a['id'])}</td><td>{esc(a['severity'])}</td>"
                           f"<td>{esc(a.get('detail') or '')}</td><td>{esc(run.get('faults') or '-')}</td></tr>")
    alert_rows = alert_rows or "<tr><td colspan='5' class='muted'>No alerts in the recorded history.</td></tr>"
    hist_rows = ""
    for run in reversed(history[-50:]):
        checks_ok = sum(c["ok"] for c in run["checks"])
        link = f"<a href='{esc(run['url'])}'>{esc(run['run_id'])}</a>" if run.get("url") else esc(run["run_id"])
        hist_rows += (f"<tr><td>{esc(run['at'])}</td><td>{link}</td><td>{esc(run['mode'])}</td>"
                      f"<td>{esc(run.get('faults') or '-')}</td><td class='n'>{checks_ok}/{len(run['checks'])}</td>"
                      f"<td class='n'>{run['slo']['passed']}/{len(run['slo']['slos'])}</td>"
                      f"<td>{esc(', '.join(run['alerts']) or 'none')}</td></tr>")
    banner = ("All systems operational" if healthy else
              "Degraded: " + (", ".join(last["alerts"]) or "check or SLO failure"))
    repo = f" &middot; <a style='color:#9fc3ff' href='{esc(repo_url)}'>source</a>" if repo_url else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MobilityTrack API status (fictional lab)</title><style>{CSS}</style></head>
<body><header><h1>MobilityTrack API status</h1>
<p>Synthetic monitoring of a fictional API, run in GitHub Actions every 6 hours against the containerised stack.
Last run {esc(last['at'])}{repo}</p></header>
<main>
<div class="banner {'ok' if healthy else 'bad'}" id="banner">{esc(banner)}</div>
<section id="uptime"><h2>Uptime per synthetic check</h2>
<table><thead><tr><th>Check</th><th>Now</th><th>Uptime</th><th>Passed runs</th><th>Avg latency (ms)</th></tr></thead>
<tbody>{up_rows}</tbody></table></section>
<section id="slos"><h2>SLOs (latest run, {last['slo']['requests']} requests in window)</h2>
<table><thead><tr><th>SLO</th><th>Status</th><th>SLI</th><th>Objective</th><th>Burn rate</th>
<th>Definition</th></tr></thead>
<tbody>{slo_rows}</tbody></table>
<small>Burn rate = observed bad share / error budget for the evaluation window;
above 1.0 the budget is overspent.</small>
</section>
<section id="alerts"><h2>Recent alerts</h2>
<table><thead><tr><th>Run time</th><th>Alert</th><th>Severity</th><th>Detail</th><th>Injected fault</th></tr></thead>
<tbody>{alert_rows}</tbody></table></section>
{_deploy_section(events or [])}
{_eval_section(evaluation)}
<section id="history"><h2>Run history (latest 50 of {len(history)})</h2>
<table><thead><tr><th>Time (UTC)</th><th>Run</th><th>Mode</th><th>Fault</th><th>Checks OK</th><th>SLOs met</th>
<th>Alerts</th></tr></thead><tbody>{hist_rows}</tbody></table></section>
</main></body></html>
"""


def build(history_in: Path | None, run: dict | None, out_dir: Path, repo_url: str = "",
          events_in: Path | None = None, new_events: list[dict] | None = None,
          evaluation: dict | None = None) -> list[dict]:
    """Write index.html, history.json and events.json. A deploy adds events, a monitoring run adds a run."""
    history = _load_list(history_in)
    if run:
        history = append(history, run)
    events = (_load_list(events_in) + (new_events or []))[-MAX_EVENTS:]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "history.json").write_text(json.dumps(history, indent=1), encoding="utf-8")
    (out_dir / "events.json").write_text(json.dumps(events, indent=1), encoding="utf-8")
    (out_dir / "index.html").write_text(render(history, repo_url, events, evaluation), encoding="utf-8")
    return history
