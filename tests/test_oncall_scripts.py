"""On-call toolkit (scripts/oncall/*.sh, scripts/secret_scan.sh): exit codes and output, run with Bash."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from triage_lab import monitoring

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "evidence" / "v2" / "request_logs"


def _bash() -> str | None:
    if os.name == "nt":   # Git Bash, not the WSL launcher in System32
        for c in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if Path(c).exists():
                return c
        return None
    return shutil.which("bash")


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")


def run(script: str, *args: str, cwd: Path = ROOT, env: dict | None = None) -> subprocess.CompletedProcess:
    full_env = {**os.environ, "PYTHON": Path(sys.executable).as_posix(), **(env or {})}
    return subprocess.run([BASH, script, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=full_env, timeout=120)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_log(path: Path, records: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def rec(ts: str, route: str, status: int, latency: float, code: str | None = None, rid: str = "r") -> dict:
    return {"ts": ts, "route": route, "status": status, "latency_ms": latency, "error_code": code, "request_id": rid}


# --------------------------------------------------------------------------
# log_triage.sh
# --------------------------------------------------------------------------
def test_log_triage_summarises_incident_logs_and_matches_python_p95():
    files = [(LOGS / f"api_drill-{inc}-faulted.jsonl").as_posix() for inc in ("INC-001", "INC-006")]
    r = run("scripts/oncall/log_triage.sh", *files)
    assert r.returncode == 0, r.stderr
    assert "requests=150 2xx=110 3xx=0 4xx=40 5xx=0" in r.stdout
    assert "40  AUTH_INVALID_SCHEME          http 401" in r.stdout
    recs = monitoring.read_logs([Path(f) for f in files])
    p95 = monitoring.percentile([x["latency_ms"] for x in recs if x["route"] == "/employees/{employee_id}/travel"], 95)
    line = next(ln for ln in r.stdout.splitlines() if ln.startswith("/employees/{employee_id}/travel") and "." in ln
                and len(ln.split()) == 5)
    assert float(line.split()[3]) == pytest.approx(p95, abs=0.01)
    assert "RESULT: no 5xx in window" in r.stdout


def test_log_triage_exit_1_when_server_errors(tmp_path):
    log = write_log(tmp_path / "api_x.jsonl", [
        rec("2026-12-10T10:00:00.000Z", "/travel", 500, 12, "INTERNAL_ERROR", "a1"),
        rec("2026-12-10T10:00:01.000Z", "/travel", 201, 8),
        rec("2026-12-10T10:00:02.000Z", "/travel", 503, 9, "INTERNAL_ERROR", "a2"),
    ])
    r = run("scripts/oncall/log_triage.sh", "-d", tmp_path.as_posix())
    assert r.returncode == 1
    assert "2 server error(s)" in r.stdout and "a2,a1" in r.stdout   # most recent request id first
    assert log.exists()


def test_log_triage_time_window_and_route_filter(tmp_path):
    write_log(tmp_path / "api_x.jsonl", [
        rec("2026-12-10T09:59:59.000Z", "/travel", 500, 1, "INTERNAL_ERROR"),
        rec("2026-12-10T10:00:05.000Z", "/employees/{employee_id}", 401, 2, "AUTH_INVALID_SCHEME"),
        rec("2026-12-10T10:00:06.000Z", "/travel", 422, 3, "VALIDATION_DATE_FORMAT"),
    ])
    r = run("scripts/oncall/log_triage.sh", "-d", tmp_path.as_posix(), "--since", "2026-12-10T10:00:00Z",
            "--until", "2026-12-10T10:01:00Z")
    assert r.returncode == 0 and "requests=2 " in r.stdout and "INTERNAL_ERROR" not in r.stdout
    r = run("scripts/oncall/log_triage.sh", "-d", tmp_path.as_posix(), "--route", "/employees")
    assert "requests=1 " in r.stdout and "AUTH_INVALID_SCHEME" in r.stdout and "VALIDATION" not in r.stdout


def test_log_triage_error_exit_codes(tmp_path):
    assert run("scripts/oncall/log_triage.sh", "--bogus").returncode == 2
    assert run("scripts/oncall/log_triage.sh", "--top", "x").returncode == 2
    assert run("scripts/oncall/log_triage.sh", "-d", (tmp_path / "none").as_posix()).returncode == 3
    write_log(tmp_path / "api_x.jsonl", [rec("2020-01-01T00:00:00.000Z", "/health", 200, 1)])
    r = run("scripts/oncall/log_triage.sh", "-d", tmp_path.as_posix(), "--last", "5")
    assert r.returncode == 4 and "no requests in window" in r.stdout


# --------------------------------------------------------------------------
# probe.sh against the real API (uvicorn in a thread, moto in-process)
# --------------------------------------------------------------------------
@pytest.fixture
def live_api(lab):
    import uvicorn

    from triage_lab.api import app
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


def test_probe_passes_against_healthy_api(live_api):
    r = run("scripts/oncall/probe.sh", "-u", live_api)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("check=")]
    assert [ln.split()[0] for ln in lines] == ["check=health", "check=auth_token", "check=read_travel"]
    assert all("http=200" in ln and "result=PASS" in ln for ln in lines)


def test_probe_detects_inc001_lowercase_bearer_401(live_api, monkeypatch):
    monkeypatch.setenv("INJECT_FAULTS", "INC-001")
    r = run("scripts/oncall/probe.sh", "-u", live_api)
    assert r.returncode == 1
    assert "check=read_travel http=401" in r.stdout and "result=FAIL" in r.stdout
    assert "check=health http=200" in r.stdout and "check=auth_token http=200" in r.stdout


def test_probe_latency_threshold_and_usage(live_api):
    r = run("scripts/oncall/probe.sh", "-u", live_api, "--max-latency-ms", "0")
    assert r.returncode == 1 and "result=FAIL" in r.stdout
    assert run("scripts/oncall/probe.sh", "--nope").returncode == 2
    assert run("scripts/oncall/probe.sh", "-t", "abc").returncode == 2


def test_probe_unreachable_api_fails():
    r = run("scripts/oncall/probe.sh", "-u", f"http://127.0.0.1:{free_port()}", "-t", "2")
    assert r.returncode == 1
    assert "check=health http=000" in r.stdout and "reason=no_token" in r.stdout


# --------------------------------------------------------------------------
# sysinfo.sh
# --------------------------------------------------------------------------
def test_sysinfo_ports_and_thresholds():
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        port = srv.getsockname()[1]
        ok = run("scripts/oncall/sysinfo.sh", "--ports", f"api:{port}", "--mem-min-mb", "0", "--disk-max-pct", "100")
        assert ok.returncode == 0, ok.stdout
        assert f"OK   api 127.0.0.1:{port}" in ok.stdout and "RESULT: all checks passed" in ok.stdout
        disk = run("scripts/oncall/sysinfo.sh", "--ports", f"api:{port}", "--mem-min-mb", "0", "--disk-max-pct", "0")
        assert disk.returncode == 1 and "FAIL disk" in disk.stdout
    closed = run("scripts/oncall/sysinfo.sh", "--ports", f"api:{free_port()}", "--mem-min-mb", "0")
    assert closed.returncode == 1 and "not reachable" in closed.stdout


def test_sysinfo_usage_errors():
    assert run("scripts/oncall/sysinfo.sh", "--what").returncode == 2
    assert run("scripts/oncall/sysinfo.sh", "--ports", "api:http").returncode == 2
    assert run("scripts/oncall/sysinfo.sh", "--disk-path", "/no/such/dir").returncode == 2


# --------------------------------------------------------------------------
# secret_scan.sh
# --------------------------------------------------------------------------
def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_secret_scan_flags_keys_and_allows_demo_values(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "secret_scan.sh", repo / "scripts" / "secret_scan.sh")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.invalid")
    (repo / "ok.py").write_text("transport.connect(username=u, password=config.SFTP_PASSWORD)\n"
                                "# the scan looks for `password=` in diffs\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "clean")
    clean = run("scripts/secret_scan.sh", "--all-history", cwd=repo)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "0 findings" in clean.stdout
    fake_key = "AKIA" + "ABCDEFGHIJKLMNOP"      # built at runtime so this test file is not itself a finding
    (repo / "bad.env").write_text(f"KEY={fake_key}\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "oops")
    dirty = run("scripts/secret_scan.sh", "--all-history", cwd=repo)
    assert dirty.returncode == 1
    assert "FINDINGS in tracked files" in dirty.stdout and "FINDINGS in commit diffs" in dirty.stdout
    assert run("scripts/secret_scan.sh", "--bad", cwd=repo).returncode == 2
