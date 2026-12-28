"""Support ticket intake, automatic triage, lifecycle and SLA tracking (SQLite).

store.py   SQLite schema, lifecycle state machine, timestamps and events
triage.py  priority / category / KB match / owner / SLA due / first response from ticket text
sla.py     business-hours clock from docs/sla-policy.md
"""
