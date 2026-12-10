"""Incident drills: inject fault -> traffic -> DETECT -> evidence -> fix -> VALIDATE.

Each drill starts its own API build on DRILL_API_PORT ("faulted" build with
INJECT_FAULTS set, then the "fixed" build without it), so detection and
validation are done with the same checks against both builds. Durations are
automated drill time (machine time from fault enabled to validation passed),
not human resolution time.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import api_logging, athena, aws, config, loader, replica, services, sftp_client, traffic

BASE = f"http://{config.API_HOST}:{config.DRILL_API_PORT}"
COLLECTION = config.ROOT / "postman" / "MobilityTrack.postman_collection.json"
ENVIRONMENT = config.ROOT / "postman" / "MobilityTrack.local.postman_environment.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Timeline:
    def __init__(self):
        self.events: list[dict] = []
        self._t0 = time.perf_counter()

    def mark(self, step: str, note: str = "") -> None:
        self.events.append({"step": step, "at": now_iso(),
                            "t_plus_s": round(time.perf_counter() - self._t0, 1), "note": note})

    def seconds(self) -> float:
        """Automated drill time: fault enabled -> last step (validated)."""
        start = next(e["t_plus_s"] for e in self.events if e["step"] == "fault_enabled")
        return round(self.events[-1]["t_plus_s"] - start, 1)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def evidence_dir(inc: str) -> Path:
    d = config.EVIDENCE_DIR / inc
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def write_csv(path: Path, cols: list[str], rows: list) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)


class ApiBuild:
    """Run one API build (faulted or fixed) on the drill port."""

    def __init__(self, instance: str, faults: str = ""):
        self.instance, self.faults, self.proc = instance, faults, None

    def __enter__(self):
        if services.port_open(config.DRILL_API_PORT):
            raise RuntimeError(f"port {config.DRILL_API_PORT} busy")
        env = services.child_env(API_INSTANCE=self.instance, INJECT_FAULTS=self.faults)
        self.proc = services.spawn(f"api-{self.instance}", services.api_args(config.DRILL_API_PORT), env)
        if not services.wait_port(config.DRILL_API_PORT, 60):
            raise RuntimeError(f"API build {self.instance} did not start")
        health = requests.get(f"{BASE}/health", timeout=10).json()
        assert health["faults_active"] == sorted(f for f in self.faults.split(",") if f), health
        return self

    def __exit__(self, *exc):
        time.sleep(2.5)  # let the CloudWatch shipper flush its 1 s batches
        services.kill_tree(self.proc.pid)
        for _ in range(40):
            if not services.port_open(config.DRILL_API_PORT):
                break
            time.sleep(0.25)


def cloudwatch_events(term: str, instance: str, start_ms: int) -> list[dict]:
    """filter_log_events with a term pattern, refined client-side by parsing the JSON.

    moto evaluates term patterns but ignores JSON patterns such as { $.status = 401 },
    so the JSON refinement happens here. On real CloudWatch the JSON pattern works directly.
    """
    logs = aws.client("logs")
    kwargs = {"logGroupName": config.LOG_GROUP, "filterPattern": term, "startTime": start_ms}
    events = []
    while True:
        page = logs.filter_log_events(**kwargs)
        for ev in page.get("events", []):
            msg = json.loads(ev["message"])
            if msg.get("instance") == instance:
                events.append({"logStreamName": ev["logStreamName"], **msg})
        token = page.get("nextToken")
        if not token or token == kwargs.get("nextToken"):
            break
        kwargs["nextToken"] = token
    return events


def newman(folder: str | None, out: Path, label: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    json_out = out / f"newman_{label}.json"
    args = ["npx.cmd" if os.name == "nt" else "npx", "newman", "run", str(COLLECTION), "-e", str(ENVIRONMENT),
            "--env-var", f"baseUrl={BASE}", "-r", "cli,json,junit",
            "--reporter-json-export", str(json_out), "--reporter-junit-export", str(out / f"newman_{label}.xml"),
            "--color", "off", "--disable-unicode"]
    if folder:
        args += ["--folder", folder]
    proc = subprocess.run(args, cwd=config.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / f"newman_{label}.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    return newman_stats(json_out)


def slim_newman_export(json_out: Path) -> None:
    """Drop raw response bodies from a newman JSON export (keeps stats, assertions, failures).

    The faulted INC-005 run returns tens of MB of leaked report rows; evidence keeps the
    counts and status codes, not the bodies.
    """
    data = json.loads(json_out.read_text(encoding="utf-8"))
    for ex in data.get("run", {}).get("executions", []):
        resp = ex.get("response") or {}
        if "stream" in resp:
            resp["stream"] = {"omitted_bytes": len(resp["stream"].get("data", []))}
    json_out.write_text(json.dumps(data, indent=1), encoding="utf-8")


def newman_stats(json_out: Path) -> dict:
    slim_newman_export(json_out)
    run = json.loads(json_out.read_text(encoding="utf-8"))["run"]
    st = run["stats"]
    failures = [{"item": f["source"]["name"], "assertion": f["error"].get("test") or f["error"].get("name"),
                 "message": f["error"]["message"][:200]} for f in run.get("failures", [])]
    return {"requests": st["requests"]["total"], "requests_failed": st["requests"]["failed"],
            "assertions": st["assertions"]["total"], "assertions_failed": st["assertions"]["failed"],
            "failures": failures}


# --------------------------------------------------------------------------
# INC-001  Auth: lowercase "bearer" rejected
# --------------------------------------------------------------------------
def _auth_traffic(n: int = 40) -> dict:
    s = requests.Session()
    s.headers["User-Agent"] = traffic.UA
    integ = traffic.token(BASE, "brm-hr-integration")
    admin = traffic.token(BASE, "ald-admin")
    stats = {"integration_requests": 0, "integration_2xx": 0, "portal_requests": 0, "portal_2xx": 0}
    brm_emps = traffic.employees_of("BRM", n)
    ald_emps = traffic.employees_of("ALD", n)
    for i in range(n):
        st, _, _ = traffic.call(s, "GET", f"{BASE}/employees/{brm_emps[i]}",
                                headers={"Authorization": f"bearer {integ}"})  # upstream HR system style
        stats["integration_requests"] += 1
        stats["integration_2xx"] += st < 300
        st, _, _ = traffic.call(s, "GET", f"{BASE}/employees/{ald_emps[i]}",
                                headers={"Authorization": f"Bearer {admin}"})
        stats["portal_requests"] += 1
        stats["portal_2xx"] += st < 300
    return stats


def drill_inc001() -> dict:
    inc, ev, tl = "INC-001", evidence_dir("INC-001"), Timeline()
    tl.mark("fault_enabled", "deploy build with INJECT_FAULTS=INC-001")
    start_ms = int(time.time() * 1000)
    with ApiBuild("drill-INC-001-faulted", "INC-001"):
        before_traffic = _auth_traffic()
    events = cloudwatch_events('"AUTH_INVALID_SCHEME"', "drill-INC-001-faulted", start_ms)
    by_client: dict[str, int] = {}
    for e in events:
        by_client[e.get("client_id") or "unknown"] = by_client.get(e.get("client_id") or "unknown", 0) + 1
    write_json(ev / "cloudwatch_filter_AUTH_INVALID_SCHEME_faulted.json",
               {"filterPattern": '"AUTH_INVALID_SCHEME"', "logGroup": config.LOG_GROUP,
                "matched_events": len(events), "by_client": by_client, "sample": events[:5]})
    tl.mark("detected", f"CloudWatch Logs filter: {len(events)} x 401 AUTH_INVALID_SCHEME")

    start_ms = int(time.time() * 1000)
    with ApiBuild("drill-INC-001-fixed", ""):
        tl.mark("fix_applied", "rollback to fixed build: case-insensitive scheme check")
        after_traffic = _auth_traffic()
    after_events = cloudwatch_events('"AUTH_INVALID_SCHEME"', "drill-INC-001-fixed", start_ms)
    write_json(ev / "cloudwatch_filter_AUTH_INVALID_SCHEME_fixed.json",
               {"matched_events": len(after_events), "sample": after_events[:5]})
    ok = len(after_events) == 0 and after_traffic["integration_2xx"] == after_traffic["integration_requests"]
    tl.mark("validated" if ok else "validation_failed",
            f"401 AUTH_INVALID_SCHEME after fix: {len(after_events)}")
    return {"incident": inc, "detected_via": "CloudWatch Logs filter_log_events",
            "before": {"traffic": before_traffic, "auth_invalid_scheme_401": len(events), "by_client": by_client},
            "after": {"traffic": after_traffic, "auth_invalid_scheme_401": len(after_events)},
            "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}


# --------------------------------------------------------------------------
# INC-002  Integration: DD-MM-YYYY dates -> 422
# --------------------------------------------------------------------------
def _partner_posts() -> dict:
    s = requests.Session()
    tok = traffic.token(BASE, "cdp-hr-feed")
    codes: dict[str, int] = {}
    for p in traffic.drill_payloads("CDP", 30, date_format="dmy"):
        st, _, body = traffic.call(s, "POST", f"{BASE}/travel", json=p, headers={"Authorization": f"Bearer {tok}"})
        key = str(st) + ("" if st < 400 else ":" + body.get("error", {}).get("code", ""))
        codes[key] = codes.get(key, 0) + 1
    return codes


def drill_inc002() -> dict:
    inc, ev, tl = "INC-002", evidence_dir("INC-002"), Timeline()
    tl.mark("fault_enabled", "deploy build with strict ISO-8601 parser (INJECT_FAULTS=INC-002)")
    start_ms = int(time.time() * 1000)
    with ApiBuild("drill-INC-002-faulted", "INC-002"):
        before_codes = _partner_posts()
        before_newman = newman("Travel", ev, "travel_faulted")
    events = cloudwatch_events('"VALIDATION_DATE_FORMAT"', "drill-INC-002-faulted", start_ms)
    partner = [e for e in events if e.get("client_id") == "cdp-hr-feed"]
    write_json(ev / "cloudwatch_filter_VALIDATION_DATE_FORMAT_faulted.json",
               {"filterPattern": '"VALIDATION_DATE_FORMAT"', "matched_events": len(events),
                "partner_feed_events": len(partner), "sample": events[:5]})
    tl.mark("detected", f"newman Travel folder: {before_newman['assertions_failed']} failed assertions; "
                        f"CloudWatch: {len(partner)} x 422 VALIDATION_DATE_FORMAT from partner feed")
    start_ms = int(time.time() * 1000)
    with ApiBuild("drill-INC-002-fixed", ""):
        tl.mark("fix_applied", "fixed build: parser normalises DD-MM-YYYY to ISO 8601")
        after_codes = _partner_posts()
        after_newman = newman("Travel", ev, "travel_fixed")
    after_events = cloudwatch_events('"VALIDATION_DATE_FORMAT"', "drill-INC-002-fixed", start_ms)
    after_partner = [e for e in after_events if e.get("client_id") == "cdp-hr-feed"]
    write_json(ev / "cloudwatch_filter_VALIDATION_DATE_FORMAT_fixed.json",
               {"matched_events": len(after_events), "partner_feed_events": len(after_partner),
                "note": "remaining events are the deliberate invalid-date negative test (2026-13-45)",
                "sample": after_events[:5]})
    ok = after_newman["assertions_failed"] == 0 and len(after_partner) == 0 and set(after_codes) == {"201"}
    tl.mark("validated" if ok else "validation_failed", f"partner posts after fix: {after_codes}")
    return {"incident": inc, "detected_via": "newman (Postman collection) + CloudWatch Logs",
            "before": {"partner_posts": before_codes, "newman": before_newman,
                       "date_format_422_partner": len(partner), "date_format_422_all": len(events)},
            "after": {"partner_posts": after_codes, "newman": after_newman,
                      "date_format_422_partner": len(after_partner), "date_format_422_all": len(after_events)},
            "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}


# --------------------------------------------------------------------------
# INC-003  Data: re-delivered SFTP file loaded twice
# --------------------------------------------------------------------------
def _dynamo_dedupe(source_file: str) -> int:
    """Source-side cleanup matching f01: keep the earliest-loaded copy per natural key."""
    table = aws.table(config.TRAVEL_TABLE)
    items, kwargs = [], {"FilterExpression": "source_file = :f", "ExpressionAttributeValues": {":f": source_file}}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    groups: dict[tuple, list[dict]] = {}
    for it in items:
        groups.setdefault((it["employee_id"], it["country"], it["start_date"], it["end_date"]), []).append(it)
    removed = 0
    with table.batch_writer() as bw:
        for copies in groups.values():
            copies.sort(key=lambda x: (x["loaded_at"], x["record_id"]))
            for extra in copies[1:]:
                bw.delete_item(Key={"record_id": extra["record_id"]})
                removed += 1
    return removed


def _deliver(batch: Path, delivery_date: str) -> list[dict]:
    staged = config.RUN_DIR / "outbound" / batch.name
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(batch, staged)
    sftp_client.upload([staged])
    return loader.process_inbound(delivery_date)


def _pg_dump(ev: Path, sql_name: str, label: str) -> int:
    cols, rows = replica.run_file(config.SQL_DIR / "validation" / sql_name)
    write_csv(ev / f"{Path(sql_name).stem}_{label}.csv", cols, rows)
    return len(rows)


def drill_inc003() -> dict:
    inc, ev, tl = "INC-003", evidence_dir("INC-003"), Timeline()
    batch = config.SEED_DIR / "drill" / "travel_batch_20261208.csv"
    replica.sync()
    baseline = replica.validation_summary()
    write_json(ev / "validation_summary_baseline.json", baseline)

    os.environ["INJECT_FAULTS"] = "INC-003"
    tl.mark("fault_enabled", "loader build without checksum registry check / natural keys")
    first = _deliver(batch, "2026-12-09")
    second = _deliver(batch, "2026-12-10")  # upstream re-sends the same file next morning
    sync_fault = replica.sync()
    during = replica.validation_summary()
    write_json(ev / "validation_summary_during_incident.json", during)
    dup_rows = _pg_dump(ev, "v01_duplicate_travel_records.sql", "during")
    flag_rows = _pg_dump(ev, "v05_employees_183_days.sql", "during")
    _pg_dump(ev, "v07_file_redeliveries.sql", "during")
    athena.refresh()
    con = athena.connect()
    a04_cols, a04_rows = athena.run_query("a04_duplicate_file_detection.sql", ev / "athena", con)
    _, a05_rows = athena.run_query("a05_duplicate_booking_refs.sql", ev / "athena", con)
    con.close()
    tl.mark("detected", f"PostgreSQL validation: {during['duplicate_rows']} duplicate rows, "
                        f"{during['false_flags_183']} false 183-day flags; Athena-style: "
                        f"{len(a04_rows)} file(s) delivered more than once")

    os.environ.pop("INJECT_FAULTS", None)
    rc, transcript = replica.run_psql_script(config.SQL_DIR / "fixes" / "f01_inc003_remove_duplicate_travel.sql")
    (ev / "f01_safe_fix_transcript.txt").write_text(transcript, encoding="utf-8")
    after_sql_fix = replica.validation_summary()
    dynamo_removed = _dynamo_dedupe(batch.name)
    tl.mark("fix_applied", f"idempotent loader deployed; f01 safe SQL fix rc={rc}; "
                           f"DynamoDB source duplicates removed={dynamo_removed}")

    third = _deliver(batch, "2026-12-10")  # same file again: must be skipped now
    replica.sync()
    after = replica.validation_summary()
    write_json(ev / "validation_summary_after_fix.json", after)
    _pg_dump(ev, "v01_duplicate_travel_records.sql", "after")
    _pg_dump(ev, "v05_employees_183_days.sql", "after")
    _pg_dump(ev, "v07_file_redeliveries.sql", "after")
    ok = (rc == 0 and after["duplicate_rows"] == 0 and after["false_flags_183"] == 0
          and after["flags_183"] == after["flags_183_dedup"]
          and third[0]["status"] == "SKIPPED_DUPLICATE")
    tl.mark("validated" if ok else "validation_failed",
            f"re-delivery now {third[0]['status']}; duplicates={after['duplicate_rows']}")
    return {"incident": inc, "detected_via": "PostgreSQL validation SQL + Athena-style SQL (DuckDB) over S3",
            "baseline": baseline, "during": during, "after_sql_fix": after_sql_fix, "after": after,
            "loads": {"first": first, "second": second, "redelivery_after_fix": third},
            "duplicate_rows_detected": during["duplicate_rows"], "duplicate_rows_listed_v01": dup_rows,
            "flag_rows_v05_during": flag_rows,
            "sql_fix_rc": rc, "dynamodb_duplicates_removed": dynamo_removed,
            "athena_duplicate_files": [dict(zip(a04_cols, r)) for r in a04_rows],
            "athena_duplicate_booking_refs_sampled": len(a05_rows), "replica_during": sync_fault,
            "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}


# --------------------------------------------------------------------------
# INC-004  UI: submit button does nothing (console TypeError)
# --------------------------------------------------------------------------
def _browser_check(ev: Path, label: str) -> dict:
    from playwright.sync_api import sync_playwright

    console, page_errors, posts = [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 900})
        page.on("console", lambda m: console.append({"type": m.type, "text": m.text}))
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("response", lambda r: posts.append({"url": r.url, "status": r.status})
                if r.request.method == "POST" and r.url.endswith("/travel") else None)
        page.goto(f"{BASE}/ui")
        page.click("#login-btn")
        page.wait_for_function("document.getElementById('login-status').textContent.startsWith('Signed in')",
                               timeout=10000)
        page.fill("#employee-id", ui_employee())
        page.click("#submit-btn")
        page.wait_for_timeout(2000)
        status_text = page.text_content("#submit-status")
        page.screenshot(path=str(ev / f"ui_{label}.png"), full_page=True)
        browser.close()
    result = {"page_errors": page_errors, "console": console, "travel_posts": posts, "submit_status": status_text}
    write_json(ev / f"browser_console_{label}.json", result)
    return result


def ui_employee() -> str:
    with open(config.SEED_DIR / "employees.csv", encoding="utf-8") as fh:
        return next(r["employee_id"] for r in csv.DictReader(fh) if r["firm_id"] == "ALD")


def _static_check(ev: Path, label: str) -> dict:
    """Fallback when no browser is available: compare script element id with page markup."""
    js = requests.get(f"{BASE}/ui/app.js", timeout=10).text
    html = requests.get(f"{BASE}/ui", timeout=10).text
    ok = 'getElementById("submit-btn")' in js and 'id="submit-btn"' in html
    result = {"mode": "static", "script_targets_existing_id": ok}
    write_json(ev / f"static_check_{label}.json", result)
    return result


def drill_inc004() -> dict:
    inc, ev, tl = "INC-004", evidence_dir("INC-004"), Timeline()
    tl.mark("fault_enabled", "deploy UI build with wrong element id (INJECT_FAULTS=INC-004)")
    method = "Playwright (headless Chromium) console + network capture"
    with ApiBuild("drill-INC-004-faulted", "INC-004"):
        try:
            before = _browser_check(ev, "faulted")
        except Exception as exc:
            method = f"static DOM/script check (Playwright unavailable: {exc!r})"
            before = _static_check(ev, "faulted")
    tl.mark("detected", f"{len(before.get('page_errors', []))} uncaught TypeError(s); "
                        f"{len(before.get('travel_posts', []))} POST /travel sent")
    with ApiBuild("drill-INC-004-fixed", ""):
        tl.mark("fix_applied", "fixed build: script uses id 'submit-btn'")
        after = _browser_check(ev, "fixed") if method.startswith("Playwright") else _static_check(ev, "fixed")
    if method.startswith("Playwright"):
        ok = (not after["page_errors"] and any(p["status"] == 201 for p in after["travel_posts"])
              and (after["submit_status"] or "").startswith("Saved"))
    else:
        ok = after["script_targets_existing_id"]
    tl.mark("validated" if ok else "validation_failed", f"after fix: {after.get('submit_status')}")
    return {"incident": inc, "detected_via": method, "before": before, "after": after,
            "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}


# --------------------------------------------------------------------------
# INC-005  Access: cross-firm data exposure on the report
# --------------------------------------------------------------------------
def _report_probe() -> dict:
    s = requests.Session()
    admin = traffic.token(BASE, "ald-admin")
    viewer = traffic.token(BASE, "ald-viewer")
    out = {}
    for label, tok, params in (
        ("ald_admin_asks_for_BRM", admin, {"firm": "BRM", "min_days": 0}),
        ("ald_admin_no_firm_param", admin, {"min_days": 0}),
        ("ald_viewer_own_firm", viewer, {"min_days": 0}),
    ):
        st, ms, body = traffic.call(s, "GET", f"{BASE}/reports/days-in-country", params=params,
                                    headers={"Authorization": f"Bearer {tok}"})
        rows = body.get("rows", []) if st == 200 else []
        foreign = [r for r in rows if r["firm_id"] != "ALD"]
        out[label] = {"status": st, "rows": len(rows), "cross_firm_rows": len(foreign),
                      "cross_firm_employees": len({r["employee_id"] for r in foreign}),
                      "error": body.get("error", {}).get("code")}
    return out


def drill_inc005() -> dict:
    inc, ev, tl = "INC-005", evidence_dir("INC-005"), Timeline()
    tl.mark("fault_enabled", "deploy build without tenant filter / role check (INJECT_FAULTS=INC-005)")
    start_ms = int(time.time() * 1000)
    with ApiBuild("drill-INC-005-faulted", "INC-005"):
        before = _report_probe()
        before_newman = newman("Negative Tests", ev, "negative_faulted")
    cw = cloudwatch_events('"/reports/days-in-country"', "drill-INC-005-faulted", start_ms)
    leaked = [e for e in cw if e.get("cross_firm_rows")]
    write_json(ev / "report_probe_faulted.json", before)
    write_json(ev / "cloudwatch_report_requests_faulted.json",
               {"requests": len(cw), "requests_with_cross_firm_rows": len(leaked), "sample": leaked[:5]})
    exposed = max(v["cross_firm_rows"] for v in before.values())
    tl.mark("detected", f"newman Negative Tests: {before_newman['assertions_failed']} failed; "
                        f"{exposed} cross-firm rows returned to firm ALD")
    with ApiBuild("drill-INC-005-fixed", ""):
        tl.mark("fix_applied", "fixed build: tenant filter from token + firm_admin role check")
        after = _report_probe()
        after_newman = newman("Negative Tests", ev, "negative_fixed")
    write_json(ev / "report_probe_fixed.json", after)
    ok = (all(v["cross_firm_rows"] == 0 for v in after.values()) and after_newman["assertions_failed"] == 0
          and after["ald_admin_asks_for_BRM"]["status"] == 403 and after["ald_viewer_own_firm"]["status"] == 403)
    tl.mark("validated" if ok else "validation_failed", json.dumps({k: v["status"] for k, v in after.items()}))
    return {"incident": inc, "detected_via": "newman negative tests + CloudWatch Logs (cross_firm_rows field)",
            "before": before, "after": after, "newman_before": before_newman, "newman_after": after_newman,
            "cross_firm_rows_exposed_before": exposed,
            "cross_firm_rows_exposed_after": max(v["cross_firm_rows"] for v in after.values()),
            "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}


# --------------------------------------------------------------------------
# INC-006  Performance: Scan instead of Query
# --------------------------------------------------------------------------
def _latency_run(n: int) -> dict:
    s = requests.Session()
    tok = traffic.token(BASE, "ald-admin")
    emps = traffic.employees_of("ALD", n + 5, seed=23)
    for e in emps[:5]:  # warm-up
        traffic.call(s, "GET", f"{BASE}/employees/{e}/travel", headers={"Authorization": f"Bearer {tok}"})
    ms, statuses = [], {}
    for e in emps[5:]:
        st, t, _ = traffic.call(s, "GET", f"{BASE}/employees/{e}/travel", headers={"Authorization": f"Bearer {tok}"})
        ms.append(t)
        statuses[str(st)] = statuses.get(str(st), 0) + 1
    return {**traffic.summarize_latency(ms), "statuses": statuses}


def _server_side(instance: str) -> dict:
    path = config.LOG_DIR / f"api_{instance}.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r["route"] == "/employees/{employee_id}/travel" and r["status"] == 200]
    lat = [r["latency_ms"] for r in rows]
    scanned = [r.get("ddb_scanned", 0) for r in rows]
    return {**traffic.summarize_latency(lat), "ddb_op": sorted({r.get("ddb_op") for r in rows}),
            "avg_items_read_per_request": round(sum(scanned) / max(1, len(scanned)), 1)}


def drill_inc006(n: int = 60) -> dict:
    inc, ev, tl = "INC-006", evidence_dir("INC-006"), Timeline()
    for inst in ("drill-INC-006-faulted", "drill-INC-006-fixed"):
        (config.LOG_DIR / f"api_{inst}.jsonl").unlink(missing_ok=True)
    tl.mark("fault_enabled", "deploy build using Scan + filter (INJECT_FAULTS=INC-006)")
    with ApiBuild("drill-INC-006-faulted", "INC-006"):
        before = _latency_run(n)
    before_server = _server_side("drill-INC-006-faulted")
    athena.refresh()
    con = athena.connect()
    cols, rows = athena.run_query("a03_latency_p95_by_route.sql", ev / "athena", con)
    con.close()
    tl.mark("detected", f"client p95 {before['p95_ms']} ms; Athena-style p95 by route; "
                        f"DynamoDB {before_server['ddb_op']} reading {before_server['avg_items_read_per_request']} items/request")
    with ApiBuild("drill-INC-006-fixed", ""):
        tl.mark("fix_applied", "fixed build: Query on GSI firm-employee-index")
        after = _latency_run(n)
    after_server = _server_side("drill-INC-006-fixed")
    athena.refresh()
    con = athena.connect()
    cols, rows = athena.run_query("a03_latency_p95_by_route.sql", ev / "athena", con)
    con.close()
    improvement = round(before["p95_ms"] / max(after["p95_ms"], 0.01), 1)
    ok = after_server["ddb_op"] == ["Query"] and after["p95_ms"] < before["p95_ms"] and after["statuses"] == {"200": n}
    tl.mark("validated" if ok else "validation_failed", f"client p95 {after['p95_ms']} ms ({improvement}x faster)")
    result = {"incident": inc, "detected_via": "latency measurement + Athena-style p95 query over API logs",
              "before": {"client": before, "server": before_server},
              "after": {"client": after, "server": after_server}, "p95_speedup_x": improvement,
              "athena_p95_rows": [dict(zip(cols, r)) for r in rows if "INC-006" in str(r[0])],
              "validation_passed": ok, "timeline": tl.events, "automated_drill_seconds": tl.seconds()}
    return result


DRILLS = {"INC-001": drill_inc001, "INC-002": drill_inc002, "INC-003": drill_inc003,
          "INC-004": drill_inc004, "INC-005": drill_inc005, "INC-006": drill_inc006}


def run(incidents: list[str]) -> dict:
    config.apply_local_defaults()
    if not services.port_open(config.MOTO_PORT):
        raise SystemExit("moto server not running: python -m triage_lab start-services")
    os.environ.setdefault("API_INSTANCE", "drill-runner")
    summary_path = config.EVIDENCE_DIR / "drill_summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    for inc in incidents:
        print(f"== {inc} ...", flush=True)
        result = DRILLS[inc]()
        write_json(evidence_dir(inc) / "drill_result.json", result)
        summary[inc] = {"validation_passed": result["validation_passed"],
                        "automated_drill_seconds": result["automated_drill_seconds"],
                        "detected_via": result["detected_via"], "run_at": now_iso()}
        print(f"   {inc}: validation_passed={result['validation_passed']} "
              f"drill_time={result['automated_drill_seconds']}s", flush=True)
    write_json(summary_path, summary)
    api_logging.flush()
    return summary
