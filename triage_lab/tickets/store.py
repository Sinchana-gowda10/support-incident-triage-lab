"""SQLite ticket store with an explicit lifecycle state machine.

NEW -> TRIAGED -> IN_PROGRESS -> RESOLVED
                         \\-> ESCALATED -> RESOLVED
(TRIAGED may also go straight to RESOLVED or ESCALATED.) Every transition is timestamped on the
ticket and appended to ticket_events.
"""
from __future__ import annotations

import csv
import os
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .. import config, feedback
from . import sla, triage

TRANSITIONS = {
    "NEW": {"TRIAGED"},
    "TRIAGED": {"IN_PROGRESS", "RESOLVED", "ESCALATED"},
    "IN_PROGRESS": {"RESOLVED", "ESCALATED"},
    "ESCALATED": {"RESOLVED"},
    "RESOLVED": set(),
}
STATUS_TS = {"TRIAGED": "triaged_at", "IN_PROGRESS": "in_progress_at", "RESOLVED": "resolved_at",
             "ESCALATED": "escalated_at"}
PRIORITY_RANK = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, reported_on TEXT, created_at TEXT NOT NULL,
    firm TEXT, channel TEXT, customer_severity TEXT, text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'NEW',
    category TEXT, product_area TEXT, priority TEXT, owner_team TEXT, incident TEXT, kb_id TEXT,
    kb_score REAL, triage_rule TEXT, ack_due TEXT, resolve_due TEXT, first_response TEXT,
    first_response_at TEXT, triaged_at TEXT, in_progress_at TEXT, resolved_at TEXT, escalated_at TEXT,
    escalation_ref TEXT, resolution_note TEXT, escalate INTEGER, triage_path TEXT
);
CREATE TABLE IF NOT EXISTS ticket_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT NOT NULL REFERENCES tickets(id),
    at TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status, priority);
"""


class LifecycleError(ValueError):
    pass


def db_path() -> Path:
    return Path(os.environ.get("TICKETS_DB", config.DATA_DIR / "tickets.db"))


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = Path(path or db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
    for col, kind in (("escalate", "INTEGER"), ("triage_path", "TEXT")):      # databases made by v2
        if col not in have:
            conn.execute(f"ALTER TABLE tickets ADD COLUMN {col} {kind}")
    return conn


def get(conn: sqlite3.Connection, ticket_id: str) -> dict:
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if row is None:
        raise KeyError(f"no ticket {ticket_id}")
    return dict(row)


def transition(conn: sqlite3.Connection, ticket_id: str, to: str, now: datetime | None = None,
               note: str = "", **fields) -> dict:
    t = get(conn, ticket_id)
    if to not in TRANSITIONS[t["status"]]:
        raise LifecycleError(f"{ticket_id}: {t['status']} -> {to} is not allowed")
    now = now or datetime.now(UTC)
    fields[STATUS_TS[to]] = iso(now)
    fields["status"] = to
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE tickets SET {sets} WHERE id = ?", (*fields.values(), ticket_id))
    conn.execute("INSERT INTO ticket_events (ticket_id, at, from_status, to_status, note) VALUES (?, ?, ?, ?, ?)",
                 (ticket_id, iso(now), t["status"], to, note))
    conn.commit()
    return get(conn, ticket_id)


def add(conn: sqlite3.Connection, text: str, *, firm: str = "", channel: str = "Support ticket",
        customer_severity: str = "", source: str = "cli", ticket_id: str | None = None,
        reported_on: str | None = None, now: datetime | None = None) -> dict:
    if not text.strip():
        raise ValueError("ticket text is empty")
    now = now or datetime.now(UTC)
    if ticket_id is None:
        n = conn.execute("SELECT COUNT(*) FROM tickets WHERE id LIKE 'TKT-%'").fetchone()[0]
        ticket_id = f"TKT-{n + 1:04d}"
    conn.execute("INSERT INTO tickets (id, source, reported_on, created_at, firm, channel, customer_severity, text) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (ticket_id, source, reported_on or iso(now)[:10], iso(now), firm, channel, customer_severity, text))
    conn.execute("INSERT INTO ticket_events (ticket_id, at, from_status, to_status, note) "
                 "VALUES (?, ?, NULL, 'NEW', ?)",
                 (ticket_id, iso(now), f"received via {channel or source}"))
    conn.commit()
    return get(conn, ticket_id)


def auto_triage(conn: sqlite3.Connection, ticket_id: str, now: datetime | None = None,
                use_llm: bool = False) -> dict:
    """Classify, set priority / owner / SLA due times and draft the first response.

    KB-matched and how-to tickets get the drafted response sent at triage time (auto-acknowledged);
    the rest wait for an analyst, whose first action (start) records the acknowledgement.
    """
    t = get(conn, ticket_id)
    now = now or datetime.now(UTC)
    r = triage.classify_llm(t["text"]) if use_llm else triage.classify(t["text"])
    created = parse(t["created_at"])
    ack_due, resolve_due = sla.due(r.priority, created)
    cadence = sla.POLICY[r.priority][3]
    response = triage.first_response(r, t["firm"] or "customer", cadence)
    auto_ack = bool(r.kb_id) or r.category == "howto"
    return transition(conn, ticket_id, "TRIAGED", now, note=r.rule,
                      category=r.category, product_area=r.product_area, priority=r.priority,
                      owner_team=r.owner_team, incident=r.incident, kb_id=r.kb_id, kb_score=r.kb_score,
                      triage_rule=r.rule, escalate=int(r.escalate), triage_path=r.path,
                      ack_due=iso(ack_due), resolve_due=iso(resolve_due),
                      first_response=response, first_response_at=iso(now) if auto_ack else None)


def start(conn: sqlite3.Connection, ticket_id: str, now: datetime | None = None, note: str = "") -> dict:
    now = now or datetime.now(UTC)
    t = get(conn, ticket_id)
    extra = {} if t["first_response_at"] else {"first_response_at": iso(now)}
    return transition(conn, ticket_id, "IN_PROGRESS", now, note=note or "analyst picked up", **extra)


def resolve(conn: sqlite3.Connection, ticket_id: str, note: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    t = get(conn, ticket_id)
    extra = {} if t["first_response_at"] else {"first_response_at": iso(now)}
    return transition(conn, ticket_id, "RESOLVED", now, note=note, resolution_note=note, **extra)


# --------------------------------------------------------------------------
# intake of the 150 feedback tickets
# --------------------------------------------------------------------------
def ingest_feedback(conn: sqlite3.Connection, csv_path: Path | None = None, now: datetime | None = None,
                    use_llm: bool = False) -> dict:
    """Load data/feedback/user_feedback.csv (regenerated if missing) and triage every new ticket.

    The tickets enter the queue now (created_at = intake time, a backlog import); the original
    report date is kept in reported_on.
    """
    path = Path(csv_path or feedback.CSV)
    if not path.exists():
        df, _ = feedback.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False, lineterminator="\n")
    now = now or datetime.now(UTC)
    added = skipped = 0
    with open(path, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if conn.execute("SELECT 1 FROM tickets WHERE id = ?", (row["ticket_id"],)).fetchone():
                skipped += 1
                continue
            add(conn, row["text"], firm=row["firm"], channel=row["channel"], customer_severity=row["severity"],
                source="feedback-csv", ticket_id=row["ticket_id"], reported_on=row["date"], now=now)
            auto_triage(conn, row["ticket_id"], now, use_llm)
            added += 1
    return {"source": str(path), "added": added, "skipped_existing": skipped}


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------
def queue(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    where, args = ("WHERE status = ?", (status,)) if status else ("WHERE status != 'RESOLVED'", ())
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM tickets {where}", args)]
    return sorted(rows, key=lambda r: (PRIORITY_RANK.get(r["priority"] or "P9", 9), r["resolve_due"] or "", r["id"]))


def sla_status(t: dict, now: datetime) -> dict:
    if not t["priority"]:
        return {"ack": "untriaged", "resolution": "untriaged"}
    ack_due, resolve_due = parse(t["ack_due"]), parse(t["resolve_due"])
    if t["first_response_at"]:
        ack = "met" if parse(t["first_response_at"]) <= ack_due else "breached"
    else:
        ack = "breached" if now > ack_due else "pending"
    if t["status"] == "RESOLVED":
        res = "met" if parse(t["resolved_at"]) <= resolve_due else "breached"
    elif now > resolve_due:
        res = "breached"
    elif sla.elapsed_share(t["priority"], parse(t["created_at"]), now) >= 0.75:
        res = "at_risk"
    else:
        res = "within"
    return {"ack": ack, "resolution": res}


def sla_report(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    rows = [dict(r) for r in conn.execute("SELECT * FROM tickets")]
    by_prio: dict[str, Counter] = {}
    ack, res = Counter(), Counter()
    for t in rows:
        s = sla_status(t, now)
        ack[s["ack"]] += 1
        res[s["resolution"]] += 1
        c = by_prio.setdefault(t["priority"] or "-", Counter())
        c["tickets"] += 1
        c[f"ack_{s['ack']}"] += 1
        c[f"resolution_{s['resolution']}"] += 1
    return {"as_of": iso(now), "tickets": len(rows),
            "by_status": dict(Counter(r["status"] for r in rows)),
            "ack": dict(ack), "resolution": dict(res),
            "by_priority": {p: dict(c) for p, c in sorted(by_prio.items())}}


def accuracy(conn: sqlite3.Connection) -> dict:
    """Compare auto-triage with the generator's hidden labels (feedback tickets only)."""
    df, latent = feedback.generate()
    truth = dict(zip(df.ticket_id, latent, strict=True))
    expected_priority = {cat: v[1] for cat, v in triage.CATEGORIES.items()}
    rows = [dict(r) for r in conn.execute("SELECT * FROM tickets WHERE source = 'feedback-csv'")]
    rows = [r for r in rows if r["id"] in truth and r["category"]]
    n = len(rows)
    cat_ok = sum(r["category"] == truth[r["id"]] for r in rows)
    prio_ok = sum(r["priority"] == expected_priority[truth[r["id"]]] for r in rows)
    matched = [r for r in rows if r["kb_id"]]
    kb_ok = sum(triage.CATEGORIES[truth[r["id"]]][3] == r["incident"] for r in matched)
    incident_themes = [r for r in rows if triage.CATEGORIES[truth[r["id"]]][3]]
    confusion = Counter((truth[r["id"]], r["category"]) for r in rows if r["category"] != truth[r["id"]])
    return {"tickets": n,
            "category_accuracy": round(cat_ok / n, 4) if n else None, "category_correct": cat_ok,
            "priority_accuracy": round(prio_ok / n, 4) if n else None, "priority_correct": prio_ok,
            "kb_matched": len(matched), "kb_matched_share": round(len(matched) / n, 4) if n else None,
            "kb_match_precision": round(kb_ok / len(matched), 4) if matched else None,
            "incident_theme_tickets": len(incident_themes),
            "incident_theme_kb_recall": round(sum(1 for r in incident_themes if r["kb_id"]) / len(incident_themes), 4)
            if incident_themes else None,
            "auto_acknowledged": sum(1 for r in rows if r["first_response_at"]),
            "misclassified": [{"label": a, "predicted": b, "count": c} for (a, b), c in confusion.most_common()]}
