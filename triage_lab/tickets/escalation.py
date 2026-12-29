"""`tickets escalate <id>`: functional escalation record in the ADO work-item format of docs/escalations/.

The handover content follows docs/sla-policy.md: ticket ID, symptom as reported, impact, timeline,
evidence links, what was tried and the exact ask.
"""
from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

from .. import config
from . import store

SEVERITY = {"P1": "1 - Critical", "P2": "2 - High", "P3": "3 - Medium", "P4": "4 - Low"}
AREA = {"auth": "MobilityTrack\\API\\Auth", "dates": "MobilityTrack\\API\\Travel",
        "dupes": "MobilityTrack\\Data\\Ingest", "submit": "MobilityTrack\\UI",
        "exposure": "MobilityTrack\\API\\Reports", "slow": "MobilityTrack\\API\\Employees",
        "howto": "MobilityTrack\\Support", "feature": "MobilityTrack\\Product", "other": "MobilityTrack\\Support"}
TYPE = {"feature": "User Story"}


def out_dir() -> Path:
    return Path(os.environ.get("ESCALATION_DIR", config.DATA_DIR / "escalations"))


def render(t: dict, events: list[dict], reason: str, now: datetime, brief: dict | None = None) -> str:
    tag = "SEC" if t["category"] == "exposure" else t["category"].upper()
    linked = ", ".join(x for x in (t["id"], t["incident"], t["kb_id"]) if x)
    timeline = "\n".join(f"| {e['at']} | {e['from_status'] or '-'} | {e['to_status']} | {e['note'] or ''} |"
                         for e in events)
    runbook = {"auth": "RB-api-401-triage", "slow": "RB-log-search-athena-style", "dupes": "RB-sftp-file-reprocess",
               "dates": "RB-cloudwatch-logs-triage", "exposure": "RB-cloudwatch-logs-triage"}.get(t["category"])
    tried = [f"Auto-triage: {t['triage_rule']}."]
    if t["kb_id"]:
        tried.append(f"First response sent from {t['kb_id']} (Help Center /ui/help/{t['kb_id']}); "
                     "the client still reports the problem.")
    if runbook:
        tried.append(f"Runbook to follow before code changes: docs/runbooks/{runbook}.md.")
    handover = ""
    if brief:
        source = f"{brief['model']}, prompt {brief['prompt_version']}" if brief["path"] == "llm" else "template"
        handover = (f"## Summary for the on-call engineer\n{brief['summary']}\n\n* Impact: {brief['impact']}\n"
                    f"* First check: {brief['first_check']}\n\n_Path: {brief['path']} ({source})._\n\n")
    return f"""# ADO-{t['id']} - Escalation of ticket {t['id']} ({t['priority']})

| Field | Value |
|---|---|
| Work item type | {TYPE.get(t['category'], 'Bug')} |
| Title | [{tag}][{t['priority']}] {t['text'][:90].rstrip('.')} |
| Area path | {AREA.get(t['category'], 'MobilityTrack')} |
| Severity | {SEVERITY.get(t['priority'], '-')} |
| Priority | {t['priority'][-1] if t['priority'] else '-'} |
| State | New |
| Linked | {linked} |
| Raised by | Tier 1.5 application support (ticket queue) |
| Assigned to | {t['owner_team']} |
| Tags | escalation; {t['category']}; {t['product_area']} |

{handover}## Symptom as reported
> {t['text']}

Reported by {t['firm'] or 'unknown firm'} via {t['channel'] or 'unknown channel'} on {t['reported_on']}
(customer severity: {t['customer_severity'] or 'not given'}).

## Impact
Priority {t['priority']} under docs/sla-policy.md ({t['product_area']}). Acknowledgement due {t['ack_due']},
resolution target {t['resolve_due']}.

## Timeline
| Time (UTC) | From | To | Note |
|---|---|---|---|
{timeline}

## What was tried
{chr(10).join(f'* {x}' for x in tried)}

## Evidence
* Request logs: `scripts/oncall/log_triage.sh --last 60` and CloudWatch Logs `/triage-lab/api`
  (search by the request id the client provides).
* Matched incident record: {f'docs/incidents/{t["incident"]}.md' if t['incident'] else 'none'}.

## The ask
{reason}

_Escalated {store.iso(now)} from the ticket queue (`python -m triage_lab tickets escalate {t['id']}`)._
"""


def escalate(conn, ticket_id: str, reason: str, now: datetime | None = None, use_llm: bool = False) -> dict:
    now = now or datetime.now(UTC)
    t = store.get(conn, ticket_id)
    if t["status"] == "NEW":
        t = store.auto_triage(conn, ticket_id, now, use_llm)
    ref = f"ADO-{ticket_id}"
    path = out_dir() / f"{ref}.md"
    store.transition(conn, ticket_id, "ESCALATED", now, note=reason, escalation_ref=ref)
    t = store.get(conn, ticket_id)
    events = [dict(e) for e in conn.execute("SELECT * FROM ticket_events WHERE ticket_id = ? ORDER BY id",
                                            (ticket_id,))]
    path.parent.mkdir(parents=True, exist_ok=True)
    brief = None
    if use_llm:
        from .. import llm_tasks
        brief = llm_tasks.escalation_summary(t)
    path.write_text(render(t, events, reason, now, brief), encoding="utf-8")
    return {"ticket": ticket_id, "escalation_ref": ref, "path": str(path), "status": t["status"],
            "summary_path": brief["path"] if brief else "not requested"}
