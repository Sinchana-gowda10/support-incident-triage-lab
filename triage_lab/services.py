"""Start/stop local background services: moto (AWS), PostgreSQL (pgserver), SFTP, API."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import config

STATE = config.RUN_DIR / "services.json"
PY = sys.executable


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def wait_port(port: int, timeout: float = 45.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(port):
            return True
        time.sleep(0.25)
    return False


def child_env(**extra: str) -> dict:
    env = dict(os.environ)
    config.apply_local_defaults()
    env.update({k: os.environ[k] for k in config.LOCAL_AWS_DEFAULTS if k in os.environ})
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(config.ROOT)
    env.update(extra)
    return env


def spawn(name: str, args: list[str], env: dict | None = None) -> subprocess.Popen:
    config.RUN_DIR.mkdir(parents=True, exist_ok=True)
    log = open(config.RUN_DIR / f"{name}.log", "ab")
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            return subprocess.Popen(args, cwd=config.ROOT, env=env or child_env(), stdout=log, stderr=log,
                                    stdin=subprocess.DEVNULL,
                                    creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except OSError:
            pass  # job object does not allow breakaway; fall back to a normal child
    return subprocess.Popen(args, cwd=config.ROOT, env=env or child_env(), stdout=log, stderr=log,
                            stdin=subprocess.DEVNULL, creationflags=flags)


def kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:  # pragma: no cover
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass


def api_args(port: int) -> list[str]:
    return [PY, "-m", "uvicorn", "triage_lab.api:app", "--host", config.API_HOST, "--port", str(port),
            "--log-level", "warning", "--no-access-log"]


def _load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def _save_state(state: dict) -> None:
    config.RUN_DIR.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))


def start(with_api: bool = True) -> dict:
    from . import infra, replica

    state = _load_state()
    report = {}
    if port_open(config.MOTO_PORT):
        report["moto"] = "already running"
    else:
        p = spawn("moto", [PY, "-m", "moto.server", "-H", "127.0.0.1", "-p", str(config.MOTO_PORT)])
        state["moto"] = p.pid
        report["moto"] = f"started pid {p.pid}" if wait_port(config.MOTO_PORT) else "FAILED"
    config.apply_local_defaults()
    report["aws_resources"] = infra.bootstrap()
    report["postgres"] = replica.start_server()
    if port_open(config.SFTP_PORT):
        report["sftp"] = "already running"
    else:
        p = spawn("sftp", [PY, "-m", "triage_lab.sftp_server"])
        state["sftp"] = p.pid
        report["sftp"] = f"started pid {p.pid}" if wait_port(config.SFTP_PORT) else "FAILED"
    if with_api:
        if port_open(config.API_PORT):
            report["api"] = "already running"
        else:
            p = spawn("api", api_args(config.API_PORT), child_env(API_INSTANCE="main"))
            state["api"] = p.pid
            report["api"] = f"started pid {p.pid}" if wait_port(config.API_PORT) else "FAILED"
    _save_state(state)
    return report


def stop() -> dict:
    from . import replica

    state = _load_state()
    report = {}
    for name in ("api", "sftp", "moto"):
        pid = state.pop(name, None)
        if pid:
            kill_tree(pid)
            report[name] = f"stopped pid {pid}"
    report["postgres"] = replica.stop_server()
    _save_state(state)
    report["ports_still_open"] = [p for p in (config.API_PORT, config.MOTO_PORT, config.SFTP_PORT, config.DRILL_API_PORT)
                                  if port_open(p)]
    return report
