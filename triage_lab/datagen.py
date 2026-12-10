"""Deterministic synthetic data for MobilityTrack (fixed seed, no real people).

Outputs (data/seed/):
  employees.csv            ~2,000 employees across 3 fictional firms
  travel_history.csv       historical trips (loaded straight into DynamoDB)
  sftp_batches/*.csv       10 daily upstream batch files (delivered over SFTP)
  drill/travel_batch_20261208.csv  batch used by the INC-003 re-delivery drill
  manifest.json            counts + the seeded data-quality defects

Each employee gets a non-overlapping 2026 trip schedule that ends by
2026-12-07. A group of "near threshold" employees has one trip held back for
the INC-003 drill batch so that a duplicate load pushes them over 183 days
while a single load does not.
"""
from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

from . import config
from .repository import natural_key_id

SEED = 20261210
N_EMPLOYEES = 2000
FIRM_WEIGHTS = {"ALD": 0.40, "BRM": 0.35, "CDP": 0.25}
YEAR_START = date(2026, 1, 1)
HISTORY_END = date(2026, 11, 27)   # last start date of the historical migration
SCHEDULE_END = date(2026, 12, 7)   # all generated trips end on or before this date
DAILY_BATCH_DAYS = [HISTORY_END + timedelta(days=i) for i in range(1, 11)]  # 11-28 .. 12-07
DRILL_BATCH_NAME = "travel_batch_20261208.csv"

FIRST = ["Asha", "Ravi", "Meera", "Arjun", "Priya", "Kiran", "Nikhil", "Divya", "Sanjay", "Lakshmi",
         "Maria", "James", "Elena", "Tom", "Sofia", "Lukas", "Hana", "Kenji", "Amara", "Omar",
         "Chloe", "Noah", "Isla", "Mateo", "Zara", "Leo", "Ines", "Felix", "Mira", "Owen"]
LAST = ["Rao", "Iyer", "Shah", "Nair", "Gupta", "Menon", "Patel", "Reddy", "Das", "Kumar",
        "Smith", "Brown", "Garcia", "Muller", "Rossi", "Tanaka", "Silva", "Novak", "Haddad", "Okafor",
        "Lund", "Byrne", "Costa", "Weber", "Kim", "Moreau", "Jansen", "Popescu", "Ali", "Evans"]
DEPTS = ["Advisory", "Audit", "Engineering", "Analytics", "Delivery", "Sales"]
PURPOSES = ["client meeting", "project delivery", "conference", "training", "site visit", "secondment"]

TRAVEL_COLUMNS = ["record_id", "firm_id", "employee_id", "country", "start_date", "end_date",
                  "purpose", "source", "source_file", "loaded_at"]
BATCH_COLUMNS = ["booking_ref", "firm_id", "employee_id", "country", "start_date", "end_date", "purpose"]


def _pick_firm(rng: random.Random) -> str:
    x, acc = rng.random(), 0.0
    for firm, w in FIRM_WEIGHTS.items():
        acc += w
        if x <= acc:
            return firm
    return "CDP"


def _schedule(rng: random.Random, profile: str, home: str) -> list[tuple[str, date, date]]:
    """Non-overlapping trips inside [YEAR_START, SCHEDULE_END]."""
    trips = []
    cursor = YEAR_START + timedelta(days=rng.randint(0, 20))
    foreign = [c for c in config.COUNTRIES if c != home]
    focus = rng.choice(foreign)
    while True:
        if profile == "assignee":
            country = focus if rng.random() < 0.85 else rng.choice(foreign)
            length = rng.randint(15, 45)
        elif profile == "near":
            country = focus if rng.random() < 0.7 else rng.choice(foreign)
            length = rng.randint(8, 25)
        else:
            country = rng.choice(foreign)
            length = rng.randint(1, 12)
        end = cursor + timedelta(days=length - 1)
        if end > SCHEDULE_END:
            break
        trips.append((country, cursor, end))
        gap = rng.randint(3, 10) if profile in ("assignee", "near") else rng.randint(12, 46)
        cursor = end + timedelta(days=gap)
    return trips, focus


def generate(out_dir: Path | None = None) -> dict:
    rng = random.Random(SEED)
    out = out_dir or config.SEED_DIR
    (out / "sftp_batches").mkdir(parents=True, exist_ok=True)
    (out / "drill").mkdir(parents=True, exist_ok=True)

    employees, history, daily, drill_rows = [], [], {d: [] for d in DAILY_BATCH_DAYS}, []
    near_threshold = []
    booking = 100000
    for i in range(1, N_EMPLOYEES + 1):
        firm = _pick_firm(rng)
        home = rng.choice(["IN", "IN", "IN", "GB", "US", "DE", "SG"])
        emp_id = f"E{i:05d}"
        employees.append({
            "employee_id": emp_id, "firm_id": firm,
            "full_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            "home_country": home, "department": rng.choice(DEPTS), "status": "active",
        })
        r = rng.random()
        profile = "assignee" if r < 0.05 else "near" if r < 0.10 else "regular"
        trips, focus = _schedule(rng, profile, home)

        held_for_drill = None
        if profile == "near":
            focus_trips = [t for t in trips if t[0] == focus]
            total_focus = sum((e - s).days + 1 for _, s, e in focus_trips)
            # Keep only employees who stay under 183 with one copy of a held trip but
            # cross 183 if that trip is loaded twice.
            candidates = [t for t in focus_trips if t[1] <= HISTORY_END and
                          total_focus < config.THRESHOLD_DAYS <= total_focus + (t[2] - t[1]).days + 1]
            if candidates:
                held_for_drill = max(candidates, key=lambda t: (t[2] - t[1]).days)
                near_threshold.append({"employee_id": emp_id, "country": focus,
                                       "days_single_load": total_focus,
                                       "days_double_load": total_focus + (held_for_drill[2] - held_for_drill[1]).days + 1})
        for country, s, e in trips:
            booking += 1
            row = {"booking_ref": f"BK{booking}", "firm_id": firm, "employee_id": emp_id, "country": country,
                   "start_date": s.isoformat(), "end_date": e.isoformat(), "purpose": rng.choice(PURPOSES)}
            if (country, s, e) == (held_for_drill or (None, None, None)):
                drill_rows.append(row)
            elif s > HISTORY_END:
                daily[s].append(row)
            elif profile == "regular" and rng.random() < 0.012:
                drill_rows.append(row)  # late-submitted trips that also travel in the drill batch
            else:
                history.append(row)

    # ---- seeded data-quality backlog (found by sql/validation) -------------
    defects = {"orphan_records": 0, "overlapping_trips": 0, "invalid_trip_lengths": 0, "cross_firm_records": 0}
    emp_firm = {e["employee_id"]: e["firm_id"] for e in employees}
    for k in range(4):  # orphans: employee id that does not exist
        history.append({"booking_ref": f"BKX{k}", "firm_id": "ALD", "employee_id": f"E9{k:04d}", "country": "SG",
                        "start_date": "2026-03-02", "end_date": "2026-03-05", "purpose": "legacy import"})
        defects["orphan_records"] += 1
    for base in rng.sample(history[:5000], 6):  # overlaps: shifted copy of an existing trip
        s = date.fromisoformat(base["start_date"]) + timedelta(days=1)
        e = date.fromisoformat(base["end_date"]) + timedelta(days=2)
        history.append({**base, "booking_ref": base["booking_ref"] + "-OV",
                        "start_date": s.isoformat(), "end_date": e.isoformat()})
        defects["overlapping_trips"] += 1
    for base in rng.sample(history[5000:9000], 3):  # end before start
        history.append({**base, "booking_ref": base["booking_ref"] + "-BAD",
                        "start_date": base["end_date"], "end_date": base["start_date"],
                        "country": "CH" if base["country"] != "CH" else "NL"})
        defects["invalid_trip_lengths"] += 1
    for base in rng.sample(history[9000:12000], 2):  # tagged to the wrong firm
        wrong = next(f for f in config.FIRMS if f != emp_firm[base["employee_id"]])
        history.append({**base, "booking_ref": base["booking_ref"] + "-XF", "firm_id": wrong,
                        "country": "JP" if base["country"] != "JP" else "AU",
                        "start_date": "2026-12-01", "end_date": "2026-12-02"})
        defects["cross_firm_records"] += 1

    # ---- write files --------------------------------------------------------
    with open(out / "employees.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(employees[0]))
        w.writeheader()
        w.writerows(employees)
    with open(out / "travel_history.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=TRAVEL_COLUMNS)
        w.writeheader()
        for row in history:
            w.writerow({
                "record_id": natural_key_id(row["employee_id"], row["country"], row["start_date"], row["end_date"]),
                "firm_id": row["firm_id"], "employee_id": row["employee_id"], "country": row["country"],
                "start_date": row["start_date"], "end_date": row["end_date"], "purpose": row["purpose"],
                "source": "migration", "source_file": "legacy_export_2026-11-27.csv",
                "loaded_at": "2026-11-27T22:00:00+00:00",
            })
    batch_files = []
    for d, rows in daily.items():
        name = f"travel_batch_{d.strftime('%Y%m%d')}.csv"
        _write_batch(out / "sftp_batches" / name, rows)
        batch_files.append({"file": name, "rows": len(rows)})
    _write_batch(out / "drill" / DRILL_BATCH_NAME, drill_rows)

    manifest = {
        "seed": SEED,
        "employees": len(employees),
        "travel_history_rows": len(history),
        "daily_batches": batch_files,
        "daily_batch_rows": sum(b["rows"] for b in batch_files),
        "drill_batch": {"file": DRILL_BATCH_NAME, "rows": len(drill_rows)},
        "total_travel_rows": len(history) + sum(b["rows"] for b in batch_files) + len(drill_rows),
        "near_threshold_employees_in_drill_batch": len(near_threshold),
        "seeded_defects": defects,
        "firms": {f: sum(1 for e in employees if e["firm_id"] == f) for f in config.FIRMS},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out / "near_threshold.json").write_text(json.dumps(near_threshold, indent=2), encoding="utf-8")
    return manifest


def _write_batch(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=BATCH_COLUMNS)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    print(json.dumps(generate(), indent=2))
