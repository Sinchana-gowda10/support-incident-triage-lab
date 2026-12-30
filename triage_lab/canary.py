"""Canary release with automatic rollback, for the compose stack behind the edge proxy.

The candidate runs next to the current release. Traffic moves to it in steps; after every batch of
requests the candidate's error rate and p95 latency are compared with monitoring/slo.yaml. A breach
sends all traffic back to the current release, stops the candidate and verifies recovery.
Passing every step promotes the candidate: the api service is recreated with its image.
"""
from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import requests

from . import config, monitoring

STEPS = (20, 50, 100)
REQUESTS_PER_STEP = 60
BATCH = 10
MIN_ERRORS = 3            # one failed request is a blip, three are a pattern
MIN_LATENCY_SAMPLES = 20
SPLIT_FILE = config.ROOT / "deploy" / "edge" / "release" / "split.conf"
COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.canary.yml"]


@dataclass
class Sample:
    release: str
    status: int            # 0 = no answer
    latency_ms: float


def limits(spec: dict | None = None) -> dict:
    slos = {s["id"]: s for s in (spec or monitoring.load_spec())["slos"]}
    return {"max_error_rate": round(1 - slos["availability"]["target"], 6),
            "max_p95_ms": slos["latency_p95"]["threshold_ms"]}


def judge(samples: list[Sample], lim: dict) -> dict:
    """Measured SLIs of one release and the list of breached limits."""
    errors = sum(s.status == 0 or s.status >= 500 for s in samples)
    n = len(samples)
    rate = errors / n if n else 0.0
    p95 = monitoring.percentile([s.latency_ms for s in samples], 95)
    breaches = []
    if errors >= MIN_ERRORS and rate > lim["max_error_rate"]:
        breaches.append(f"error rate {rate:.1%} > {lim['max_error_rate']:.1%} ({errors}/{n} requests)")
    if n >= MIN_LATENCY_SAMPLES and p95 > lim["max_p95_ms"]:
        breaches.append(f"p95 {p95:.0f} ms > {lim['max_p95_ms']} ms")
    return {"requests": n, "errors": errors, "error_rate": round(rate, 4),
            "p95_ms": round(p95, 1) if p95 is not None else None, "breaches": breaches}


def split_conf(percent: int) -> str:
    share = "" if percent <= 0 else ("  * api-canary;\n" if percent >= 100 else f"  {percent}% api-canary;\n")
    rest = "" if percent >= 100 else "  * api;\n"
    return f'split_clients "$request_id" $release {{\n{share}{rest}}}\n'


@dataclass
class Compose:
    """The actions on the real stack. Tests replace this class with a fake."""
    stable: str
    candidate: str
    split_file: Path = SPLIT_FILE

    def _run(self, *args: str, image: str | None = None) -> str:
        env = {**os.environ, "IMAGE": image or self.stable, "CANARY_IMAGE": self.candidate}
        r = subprocess.run([*COMPOSE, "--profile", "canary", *args], cwd=config.ROOT, env=env, text=True,
                           capture_output=True, timeout=300)
        if r.returncode:
            raise RuntimeError(f"docker compose {args[0]} failed: {r.stderr.strip()[-400:]}")
        return r.stdout

    def start_candidate(self) -> None:
        self._run("up", "-d", "--wait", "--wait-timeout", "120", "--no-build", "--no-deps", "api-canary")

    def set_share(self, percent: int) -> None:
        self.split_file.write_text(split_conf(percent), encoding="utf-8", newline="\n")
        self._run("exec", "-T", "edge", "nginx", "-s", "reload")
        time.sleep(1)                   # old workers finish their open requests

    def stop_candidate(self) -> None:
        self._run("rm", "-sf", "api-canary")

    def promote(self) -> None:
        self._run("up", "-d", "--wait", "--wait-timeout", "120", "--no-build", "--no-deps", "api", image=self.candidate)

    def restore_stable(self) -> None:
        self._run("up", "-d", "--wait", "--wait-timeout", "120", "--no-build", "--no-deps", "api")

    def serving_image(self) -> str:
        cid = self._run("ps", "-q", "api").strip()
        return subprocess.run(["docker", "inspect", "--format", "{{.Config.Image}}", cid], text=True,
                              capture_output=True, check=True).stdout.strip()


class Traffic:
    """Client requests through the edge: employee reads and travel lookups."""

    def __init__(self, base: str, client_id: str = "ald-admin", employee: str = "E00003"):
        self.base, self.session = base.rstrip("/"), requests.Session()
        r = self.session.post(f"{self.base}/auth/token", timeout=15, json={
            "client_id": client_id, "client_secret": config.CLIENTS[client_id][0]})
        r.raise_for_status()
        self.session.headers.update({"Authorization": f"Bearer {r.json()['access_token']}",
                                     "User-Agent": "triage-lab-canary/1.0"})
        self.paths = [f"/employees/{employee}/travel", f"/employees/{employee}"]
        self.n = 0
        if any(s.status != 200 for s in self.send(2)):
            raise RuntimeError("the current release does not serve the canary traffic; not starting a rollout")

    def send(self, count: int) -> list[Sample]:
        out = []
        for _ in range(count):
            self.n += 1
            started = time.perf_counter()
            try:
                r = self.session.get(self.base + self.paths[self.n % 2], timeout=30)
                status, release = r.status_code, r.headers.get("X-Release", "unknown")
            except requests.RequestException:
                status, release = 0, "unknown"
            out.append(Sample(release, status, (time.perf_counter() - started) * 1000))
        return out


@dataclass
class Rollout:
    stack: Compose
    traffic: Traffic
    lim: dict = field(default_factory=limits)
    steps: tuple[int, ...] = STEPS
    requests_per_step: int = REQUESTS_PER_STEP
    clock: object = time.monotonic
    events: list[dict] = field(default_factory=list)

    def mark(self, event: str, detail: str = "") -> float:
        t = self.clock()
        self.events.append({"at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                            "event": event, "detail": detail})
        print(f"{self.events[-1]['at']}  {event:18} {detail}", flush=True)
        return t

    def run(self) -> dict:
        out = {"stable_image": self.stack.stable, "candidate_image": self.stack.candidate, "limits": self.lim,
               "steps": [], "outcome": None, "reason": None}
        t_live = None
        try:
            self.mark("candidate_start", self.stack.candidate)
            self.stack.start_candidate()
            self.mark("candidate_healthy", "container health check passed")
            for percent in self.steps:
                self.stack.set_share(percent)
                t_live = t_live or self.clock()
                self.mark("traffic_shifted", f"{percent}% to the candidate")
                seen: list[Sample] = []
                while len(seen) < self.requests_per_step:
                    seen += self.traffic.send(BATCH)
                    verdict = judge([s for s in seen if s.release != "api"], self.lim)
                    if verdict["breaches"]:
                        break
                stable = judge([s for s in seen if s.release == "api"], self.lim)
                out["steps"].append({"share": percent, "candidate": verdict, "stable": stable})
                self.mark("slo_check", f"{percent}%: candidate {verdict['requests']} requests, "
                                       f"{verdict['errors']} errors, p95 {verdict['p95_ms']} ms")
                if verdict["breaches"]:
                    return self._rollback(out, "; ".join(verdict["breaches"]), t_live)
            self.stack.promote()
            self.stack.set_share(0)
            self.stack.stop_candidate()
            after = judge(self.traffic.send(20), self.lim)
            if after["errors"]:
                raise RuntimeError(f"{after['errors']} of 20 requests failed after the promotion")
            self.mark("promoted", self.stack.serving_image())
            out.update(outcome="promoted", serving_image=self.stack.serving_image(), after=after)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            return self._rollback(out, f"{type(exc).__name__}: {exc}"[:300], t_live)
        finally:
            out["events"] = self.events
        return out

    def _rollback(self, out: dict, reason: str, t_live: float | None) -> dict:
        t_breach = self.mark("slo_breach", reason)
        self.stack.set_share(0)
        t_traffic = self.mark("traffic_restored", "100% to the current release")
        self.stack.stop_candidate()
        if self.stack.serving_image() != self.stack.stable:      # only after a failed promotion
            self.stack.restore_stable()
        after = self.traffic.send(20)
        verdict = judge(after, self.lim)
        ok = verdict["errors"] == 0 and all(s.release == "api" for s in after)
        t_done = self.mark("rollback_verified" if ok else "rollback_failed",
                           f"20 requests, {verdict['errors']} errors, image {self.stack.serving_image()}")
        out.update(outcome="rolled_back" if ok else "rollback_failed", reason=reason, after=verdict,
                   serving_image=self.stack.serving_image(),
                   seconds={"exposure_to_detection": round(t_breach - t_live, 2) if t_live else None,
                            "breach_to_traffic_restored": round(t_traffic - t_breach, 2),
                            "time_to_rollback": round(t_done - t_breach, 2)})
        return out
