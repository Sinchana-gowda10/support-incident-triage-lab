"""Synthetic client traffic used by the drills."""
from __future__ import annotations

import csv
import random
import statistics
import time
from datetime import date, timedelta

import requests

from . import config

UA = "triage-lab-traffic/1.0"


def token(base: str, client_id: str) -> str:
    secret = config.CLIENTS[client_id][0]
    r = requests.post(f"{base}/auth/token", json={"client_id": client_id, "client_secret": secret},
                      headers={"User-Agent": UA}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def employees_of(firm: str, n: int, seed: int = 7) -> list[str]:
    with open(config.SEED_DIR / "employees.csv", encoding="utf-8") as fh:
        ids = [r["employee_id"] for r in csv.DictReader(fh) if r["firm_id"] == firm]
    return random.Random(seed).sample(ids, n)


def drill_payloads(firm: str, n: int, date_format: str = "iso") -> list[dict]:
    """Deterministic future-dated trips (Dec 2026) that do not overlap seeded history."""
    out = []
    for i, emp in enumerate(employees_of(firm, n, seed=11)):
        start = date(2026, 12, 15) + timedelta(days=i % 3)
        end = start + timedelta(days=1)
        fmt = (lambda d: d.strftime("%d-%m-%Y")) if date_format == "dmy" else (lambda d: d.isoformat())
        out.append({"employee_id": emp, "country": config.COUNTRIES[i % len(config.COUNTRIES)],
                    "start_date": fmt(start), "end_date": fmt(end), "purpose": "drill traffic"})
    return out


def call(session: requests.Session, method: str, url: str, **kw) -> tuple[int, float, dict]:
    t0 = time.perf_counter()
    r = session.request(method, url, timeout=120, **kw)
    ms = (time.perf_counter() - t0) * 1000
    try:
        body = r.json()
    except ValueError:
        body = {}
    return r.status_code, ms, body


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(p) - 1]


def summarize_latency(ms: list[float]) -> dict:
    return {"requests": len(ms), "p50_ms": round(percentile(ms, 50), 1), "p95_ms": round(percentile(ms, 95), 1),
            "max_ms": round(max(ms), 1) if ms else 0.0, "mean_ms": round(statistics.fmean(ms), 1) if ms else 0.0}


def synthetic_mix(base: str, n: int = 40) -> dict:
    """Client traffic for the monitoring run: n integration calls (HR system style, lower-case
    `bearer` scheme), n portal calls and n travel-history lookups, plus one portal travel create."""
    s = requests.Session()
    s.headers["User-Agent"] = UA
    integ = token(base, "brm-hr-integration")
    admin = token(base, "ald-admin")
    brm, ald = employees_of("BRM", n), employees_of("ALD", n)
    out: dict[str, dict] = {}
    lat: list[float] = []

    def record(kind: str, status: int, ms: float) -> None:
        c = out.setdefault(kind, {"requests": 0, "2xx": 0, "4xx": 0, "5xx": 0})
        c["requests"] += 1
        c[f"{status // 100}xx"] = c.get(f"{status // 100}xx", 0) + 1
        if kind == "travel_lookup":
            lat.append(ms)

    for i in range(n):
        st, ms, _ = call(s, "GET", f"{base}/employees/{brm[i]}", headers={"Authorization": f"bearer {integ}"})
        record("integration", st, ms)
        st, ms, _ = call(s, "GET", f"{base}/employees/{ald[i]}", headers={"Authorization": f"Bearer {admin}"})
        record("portal", st, ms)
        st, ms, _ = call(s, "GET", f"{base}/employees/{ald[i]}/travel", headers={"Authorization": f"Bearer {admin}"})
        record("travel_lookup", st, ms)
    payload = drill_payloads("ALD", 1)[0]
    st, ms, _ = call(s, "POST", f"{base}/travel", json=payload, headers={"Authorization": f"Bearer {admin}"})
    record("travel_create", st, ms)
    return {"base": base, "by_kind": out, "travel_lookup_latency": summarize_latency(lat)}
