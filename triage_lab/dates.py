"""Date parsing for inbound travel records."""
from __future__ import annotations

import re
from datetime import date, datetime

from . import faults
from .errors import ApiError

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY = re.compile(r"^\d{2}-\d{2}-\d{4}$")


def parse_travel_date(value: str, field: str) -> date:
    """Return a date from ISO 8601 (YYYY-MM-DD) or partner DD-MM-YYYY input.

    The fixed parser normalises the partner format (INC-002). With the fault
    active, only strict ISO 8601 is accepted, which reproduces the 422s.
    """
    text = (value or "").strip()
    try:
        if _ISO.match(text):
            return date.fromisoformat(text)
        if _DMY.match(text) and not faults.is_active("INC-002"):
            return datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        pass
    raise ApiError(
        422,
        "VALIDATION_DATE_FORMAT",
        f"{field} '{value}' is not a valid date; expected YYYY-MM-DD",
    )
