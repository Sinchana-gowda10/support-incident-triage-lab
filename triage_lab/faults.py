"""Fault injection switches for the incident drills.

INJECT_FAULTS controls which known defects are re-introduced:
  unset / ""  -> fixed behaviour (default, production-like)
  "INC-001,INC-005" -> only those faults
  "all"        -> every fault

The faulty code paths are kept side-by-side with the fixed ones so each
incident can be reproduced, detected and validated on demand.
"""
from __future__ import annotations

import os

INCIDENTS = {
    "INC-001": "Auth: 'Bearer' scheme compared case-sensitively -> valid tokens rejected (401)",
    "INC-002": "Integration: strict ISO-8601 parser rejects partner DD-MM-YYYY dates (422)",
    "INC-003": "Data: SFTP loader not idempotent -> re-delivered file loaded twice",
    "INC-004": "UI: script looks up 'submitBtn' but the element id is 'submit-btn'",
    "INC-005": "Access: /reports/days-in-country ignores caller firm and role",
    "INC-006": "Performance: travel lookup uses DynamoDB Scan + filter instead of GSI Query",
}


def active() -> set[str]:
    raw = os.environ.get("INJECT_FAULTS", "").strip()
    if not raw or raw.lower() in {"none", "0", "false", "off"}:
        return set()
    if raw.lower() == "all":
        return set(INCIDENTS)
    return {part.strip().upper() for part in raw.split(",") if part.strip()}


def is_active(incident_id: str) -> bool:
    return incident_id.upper() in active()
