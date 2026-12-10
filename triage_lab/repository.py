"""DynamoDB data access for MobilityTrack."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date

from boto3.dynamodb.conditions import Attr, Key

from . import aws, config, faults


def natural_key_id(employee_id: str, country: str, start: str, end: str) -> str:
    raw = f"{employee_id}|{country}|{start}|{end}".encode()
    return "TR-" + hashlib.sha1(raw).hexdigest()[:20]


def firm_employee_key(firm_id: str, employee_id: str) -> str:
    return f"{firm_id}#{employee_id}"


def get_employee(employee_id: str) -> dict | None:
    return aws.table(config.EMPLOYEES_TABLE).get_item(Key={"employee_id": employee_id}).get("Item")


def travel_for_employee(firm_id: str, employee_id: str, stats: dict | None = None) -> list[dict]:
    """Fetch an employee's travel records.

    Fixed path: Query on the tenant-scoped GSI (partition key firm_id#employee_id),
    which reads only that employee's items.
    INC-006 fault: full-table Scan with a filter expression (reads every item).
    """
    table = aws.table(config.TRAVEL_TABLE)
    items: list[dict] = []
    scanned = 0
    kwargs: dict
    if faults.is_active("INC-006"):
        op = "Scan"
        kwargs = {"FilterExpression": Attr("employee_id").eq(employee_id) & Attr("firm_id").eq(firm_id)}
        call = table.scan
    else:
        op = "Query"
        kwargs = {
            "IndexName": config.TRAVEL_GSI,
            "KeyConditionExpression": Key("firm_employee").eq(firm_employee_key(firm_id, employee_id)),
        }
        call = table.query
    while True:
        page = call(**kwargs)
        items.extend(page.get("Items", []))
        scanned += page.get("ScannedCount", 0)
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    if stats is not None:
        stats.update({"ddb_op": op, "ddb_scanned": scanned, "ddb_returned": len(items)})
    return sorted(items, key=lambda i: i["start_date"])


def travel_for_firm(firm_id: str | None) -> list[dict]:
    table = aws.table(config.TRAVEL_TABLE)
    items: list[dict] = []
    if firm_id:
        kwargs = {"IndexName": config.FIRM_GSI, "KeyConditionExpression": Key("firm_id").eq(firm_id)}
        call = table.query
    else:  # only reachable through the INC-005 fault (no tenant filter at all)
        kwargs = {}
        call = table.scan
    while True:
        page = call(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return items


def put_travel(item: dict) -> None:
    aws.table(config.TRAVEL_TABLE).put_item(Item=item)


def trip_days_in_year(start: str, end: str, year: int) -> int:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    lo, hi = max(s, date(year, 1, 1)), min(e, date(year, 12, 31))
    return max(0, (hi - lo).days + 1)


def days_by_country(records: list[dict], year: int) -> dict[tuple[str, str, str], int]:
    """Sum travel days per (firm, employee, country) in a calendar year."""
    totals: dict[tuple[str, str, str], int] = defaultdict(int)
    for r in records:
        try:
            days = trip_days_in_year(r["start_date"], r["end_date"], year)
        except (KeyError, ValueError):
            continue
        totals[(r["firm_id"], r["employee_id"], r["country"])] += days
    return totals
