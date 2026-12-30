"""Canary rollout and automatic rollback logic, with a fake stack behind a fake edge proxy."""
from __future__ import annotations

import json

import pytest

from triage_lab import __main__ as cli
from triage_lab import canary


class FakeStack:
    def __init__(self, stable="app:1", candidate="app:2", fail_on=None):
        self.stable, self.candidate, self.fail_on = stable, candidate, fail_on
        self.share, self.image, self.calls = 0, stable, []

    def _do(self, name):
        self.calls.append(name)
        if self.fail_on == name:
            raise RuntimeError(f"{name} failed")

    def start_candidate(self):
        self._do("start_candidate")

    def set_share(self, percent):
        self.share = percent
        self.calls.append(f"share={percent}")

    def stop_candidate(self):
        self.calls.append("stop_candidate")

    def promote(self):
        self.image = self.candidate
        self._do("promote")

    def restore_stable(self):
        self.image = self.stable
        self.calls.append("restore_stable")

    def serving_image(self):
        return self.image


class FakeTraffic:
    """Splits exactly by share; the candidate answers with the given status and latency."""

    def __init__(self, stack, status=200, latency=50.0):
        self.stack, self.status, self.latency = stack, status, latency

    def send(self, count):
        k = round(count * self.stack.share / 100)
        return ([canary.Sample("api-canary", self.status, self.latency)] * k
                + [canary.Sample("api", 200, 40.0)] * (count - k))


def rollout(stack, **traffic):
    clock = iter(range(1000))
    return canary.Rollout(stack, FakeTraffic(stack, **traffic), clock=lambda: float(next(clock))).run()


def test_limits_come_from_slo_yaml():
    assert canary.limits() == {"max_error_rate": 0.005, "max_p95_ms": 1000}


def test_judge_needs_a_pattern_not_a_blip():
    lim = canary.limits()
    ok, bad = canary.Sample("api-canary", 200, 10), canary.Sample("api-canary", 500, 10)
    assert canary.judge([ok] * 20 + [bad], lim)["breaches"] == []
    assert "error rate" in canary.judge([ok] * 20 + [bad] * 3, lim)["breaches"][0]
    assert canary.judge([canary.Sample("api-canary", 0, 10)] * 3, lim)["errors"] == 3      # no answer at all
    slow = canary.Sample("api-canary", 200, 2500)
    assert canary.judge([slow] * 19, lim)["breaches"] == []                                # too few to judge p95
    assert "p95 2500 ms" in canary.judge([slow] * 20, lim)["breaches"][0]
    assert canary.judge([], lim)["p95_ms"] is None


def test_split_conf():
    assert "20% api-canary;" in canary.split_conf(20) and "* api;" in canary.split_conf(20)
    assert "canary" not in canary.split_conf(0)
    assert "* api-canary;" in canary.split_conf(100) and "* api;" not in canary.split_conf(100)
    assert canary.SPLIT_FILE.read_text(encoding="utf-8") == canary.split_conf(0)      # committed default: no canary


def test_healthy_candidate_is_promoted():
    stack = FakeStack()
    r = rollout(stack)
    assert r["outcome"] == "promoted" and r["serving_image"] == "app:2"
    assert [s["share"] for s in r["steps"]] == [20, 50, 100]
    assert stack.calls == ["start_candidate", "share=20", "share=50", "share=100", "promote", "share=0",
                           "stop_candidate"]


def test_error_breach_rolls_back_at_the_first_step():
    stack = FakeStack()
    r = rollout(stack, status=500)
    assert r["outcome"] == "rolled_back" and r["serving_image"] == "app:1" and "error rate" in r["reason"]
    assert len(r["steps"]) == 1 and r["steps"][0]["stable"]["errors"] == 0
    assert stack.share == 0 and stack.calls[-1] == "stop_candidate"
    assert r["seconds"]["time_to_rollback"] > 0 and r["seconds"]["exposure_to_detection"] > 0
    assert [e["event"] for e in r["events"]][-3:] == ["slo_breach", "traffic_restored", "rollback_verified"]


def test_latency_breach_and_failed_start_roll_back():
    r = rollout(FakeStack(), latency=3000.0)
    assert r["outcome"] == "rolled_back" and "p95" in r["reason"]
    r = rollout(FakeStack(fail_on="start_candidate"))
    assert r["outcome"] == "rolled_back" and r["seconds"]["exposure_to_detection"] is None
    stack = FakeStack(fail_on="promote")
    r = rollout(stack)
    assert r["outcome"] == "rolled_back" and "restore_stable" in stack.calls and r["serving_image"] == "app:1"


def test_compose_commands(monkeypatch, tmp_path):
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "cid\n", ""

    def fake_run(args, **kw):
        seen.append((args, kw.get("env", {})))
        return Done()

    monkeypatch.setattr(canary.subprocess, "run", fake_run)
    monkeypatch.setattr(canary.time, "sleep", lambda s: None)
    c = canary.Compose("app:1", "app:2", split_file=tmp_path / "split.conf")
    c.start_candidate()
    c.set_share(50)
    c.promote()
    c.restore_stable()
    c.stop_candidate()
    assert c.serving_image() == "cid"
    assert "50% api-canary;" in (tmp_path / "split.conf").read_text()
    assert seen[0][0][-1] == "api-canary" and seen[0][1]["CANARY_IMAGE"] == "app:2"
    assert seen[1][0][-3:] == ["nginx", "-s", "reload"]
    assert seen[2][1]["IMAGE"] == "app:2" and seen[3][1]["IMAGE"] == "app:1"
    Done.returncode, Done.stderr = 1, "boom"
    with pytest.raises(RuntimeError, match="boom"):
        c.stop_candidate()


def test_canary_cli_exit_code_follows_expectation(monkeypatch, tmp_path):
    monkeypatch.setattr(canary, "Compose", FakeStack)
    holder = {}
    real_init = FakeStack.__init__

    def init(self, *a, **k):
        real_init(self, *a, **k)
        holder["stack"] = self

    monkeypatch.setattr(FakeStack, "__init__", init)
    monkeypatch.setattr(canary, "Traffic", lambda base: type("T", (), {
        "send": lambda self, n: FakeTraffic(holder["stack"], status=500).send(n)})())
    out = tmp_path / "c.json"
    base = ["canary", "--stable", "a:1", "--candidate", "a:2", "--json", str(out)]
    assert cli.main(base) == 1
    assert cli.main([*base, "--expect", "rolled_back"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["outcome"] == "rolled_back"
