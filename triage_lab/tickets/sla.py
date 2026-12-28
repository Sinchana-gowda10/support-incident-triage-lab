"""SLA clock from docs/sla-policy.md.

P1 runs 24x7 on the wall clock. P2-P4 count business hours only: 08:00-20:00 IST, Monday-Friday
(IST is UTC+05:30 all year, so a fixed offset is exact). "1 business day" = 12 business hours.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")
DAY_START, DAY_END = 8, 20          # business hours in IST
BUSINESS_DAY_HOURS = DAY_END - DAY_START

# priority -> (ack target, resolution target, clock, update cadence)
POLICY = {
    "P1": (timedelta(minutes=15), timedelta(hours=4), "24x7", "every 30 min"),
    "P2": (timedelta(minutes=30), timedelta(hours=8), "business", "every 2 h"),
    "P3": (timedelta(hours=4), timedelta(hours=3 * BUSINESS_DAY_HOURS), "business", "daily"),
    "P4": (timedelta(hours=BUSINESS_DAY_HOURS), timedelta(hours=10 * BUSINESS_DAY_HOURS), "business", "on change"),
}


def _in_business(t: datetime) -> bool:
    local = t.astimezone(IST)
    return local.weekday() < 5 and DAY_START <= local.hour < DAY_END


def _next_business_start(t: datetime) -> datetime:
    local = t.astimezone(IST)
    day = local.replace(hour=DAY_START, minute=0, second=0, microsecond=0)
    if local.weekday() < 5 and local < day:
        return day.astimezone(UTC)
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.astimezone(UTC)


def add_business_time(start: datetime, amount: timedelta) -> datetime:
    """start + amount, counting only business hours."""
    t = start.astimezone(UTC)
    remaining = amount
    while remaining > timedelta(0):
        if not _in_business(t):
            t = _next_business_start(t)
            continue
        local = t.astimezone(IST)
        end_of_day = local.replace(hour=DAY_END, minute=0, second=0, microsecond=0).astimezone(UTC)
        step = min(remaining, end_of_day - t)
        t += step
        remaining -= step
    return t


def business_time_between(start: datetime, end: datetime) -> timedelta:
    """Business time elapsed between two instants (0 if end <= start)."""
    total = timedelta(0)
    t = start.astimezone(UTC)
    end = end.astimezone(UTC)
    while t < end:
        if not _in_business(t):
            t = min(_next_business_start(t), end)
            continue
        local = t.astimezone(IST)
        end_of_day = local.replace(hour=DAY_END, minute=0, second=0, microsecond=0).astimezone(UTC)
        step_end = min(end_of_day, end)
        total += step_end - t
        t = step_end
    return total


def due(priority: str, start: datetime) -> tuple[datetime, datetime]:
    ack, resolve, clock, _ = POLICY[priority]
    if clock == "24x7":
        return start + ack, start + resolve
    return add_business_time(start, ack), add_business_time(start, resolve)


def elapsed_share(priority: str, start: datetime, now: datetime) -> float:
    """Share of the resolution target used so far (1.0 = due now)."""
    _, resolve, clock, _ = POLICY[priority]
    used = (now - start) if clock == "24x7" else business_time_between(start, now)
    return max(0.0, used / resolve)
