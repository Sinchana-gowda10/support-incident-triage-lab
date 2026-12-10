"""SFTP batch loader: inbound CSV -> S3 raw archive -> DynamoDB.

Fixed behaviour (INC-003 permanent fix):
  1. SHA-256 checksum registry (DynamoDB table triage-lab-file-registry):
     a file whose content was already loaded is quarantined, not loaded.
  2. Natural-key record ids (employee_id|country|start|end): even if the same
     row arrives in a different file it overwrites rather than duplicates.

With INJECT_FAULTS=INC-003 the loader still writes the registry but never
checks it and assigns random record ids, reproducing the duplicate load.
"""
from __future__ import annotations

import csv
import hashlib
import io
import shutil
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from . import aws, config, faults
from .repository import natural_key_id


def _registry():
    return aws.table(config.FILE_REGISTRY_TABLE)


def already_loaded(sha: str) -> dict | None:
    item = _registry().get_item(Key={"sha256": sha}).get("Item")
    return item if item and item.get("status") == "LOADED" else None


def _parse(content: bytes) -> tuple[list[dict], list[dict]]:
    good, bad = [], []
    for row in csv.DictReader(io.StringIO(content.decode("utf-8"))):
        try:
            s, e = date.fromisoformat(row["start_date"]), date.fromisoformat(row["end_date"])
            if e < s or row["country"] not in config.COUNTRIES:
                raise ValueError("bad trip")
            good.append(row)
        except (KeyError, ValueError):
            bad.append(row)
    return good, bad


def load_file(path: Path, delivery_date: str) -> dict:
    content = path.read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    s3 = aws.client("s3")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = {"file": path.name, "sha256": sha, "delivery_date": delivery_date, "fault_active": faults.is_active("INC-003")}

    if not faults.is_active("INC-003"):
        prior = already_loaded(sha)
        if prior:
            key = f"quarantine/travel/dt={delivery_date}/{path.name}"
            s3.put_object(Bucket=config.BUCKET, Key=key, Body=content)
            _registry().update_item(
                Key={"sha256": sha},
                UpdateExpression="ADD skipped_count :one SET last_skipped_at = :t",
                ExpressionAttributeValues={":one": 1, ":t": now},
            )
            _move(path, "rejected", f"{path.stem}.duplicate-{delivery_date}{path.suffix}")
            result.update(status="SKIPPED_DUPLICATE", rows_loaded=0, s3_key=key,
                          first_loaded_at=prior.get("loaded_at"), first_delivery=prior.get("delivery_date"))
            return result

    key = f"raw/travel/dt={delivery_date}/{path.name}"
    s3.put_object(Bucket=config.BUCKET, Key=key, Body=content)
    good, bad = _parse(content)
    with aws.table(config.TRAVEL_TABLE).batch_writer(overwrite_by_pkeys=["record_id"]) as bw:
        for row in good:
            if faults.is_active("INC-003"):
                record_id = "TR-" + uuid.uuid4().hex[:20]  # defect: no natural key
            else:
                record_id = natural_key_id(row["employee_id"], row["country"], row["start_date"], row["end_date"])
            bw.put_item(Item={
                "record_id": record_id, "firm_id": row["firm_id"], "employee_id": row["employee_id"],
                "firm_employee": f"{row['firm_id']}#{row['employee_id']}",
                "country": row["country"], "start_date": row["start_date"], "end_date": row["end_date"],
                "purpose": row.get("purpose", ""), "source": "sftp", "source_file": path.name,
                "booking_ref": row.get("booking_ref", ""), "loaded_at": now,
            })
    if bad:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(bad[0]))
        w.writeheader()
        w.writerows(bad)
        s3.put_object(Bucket=config.BUCKET, Key=f"rejects/travel/dt={delivery_date}/{path.name}", Body=buf.getvalue())
    _registry().update_item(
        Key={"sha256": sha},
        UpdateExpression=(
            "SET filename = :f, #st = :st, s3_key = :k, #r = :rows, rejected_rows = :bad, "
            "delivery_date = if_not_exists(delivery_date, :d), loaded_at = if_not_exists(loaded_at, :t), "
            "last_delivery_date = :d, last_loaded_at = :t ADD load_count :one"
        ),
        ExpressionAttributeNames={"#st": "status", "#r": "rows"},
        ExpressionAttributeValues={":f": path.name, ":st": "LOADED", ":k": key, ":rows": len(good),
                                   ":bad": len(bad), ":d": delivery_date, ":t": now, ":one": 1},
    )
    _move(path, "processed", f"{path.stem}.{delivery_date}{path.suffix}")
    result.update(status="LOADED", rows_loaded=len(good), rows_rejected=len(bad), s3_key=key)
    return result


def _move(path: Path, folder: str, new_name: str) -> None:
    dest = config.SFTP_ROOT / folder
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / new_name
    if target.exists():
        target = dest / f"{Path(new_name).stem}.{uuid.uuid4().hex[:6]}{Path(new_name).suffix}"
    shutil.move(str(path), str(target))


def process_inbound(delivery_date: str | None = None) -> list[dict]:
    inbound = config.SFTP_ROOT / "inbound"
    inbound.mkdir(parents=True, exist_ok=True)
    results = []
    for path in sorted(inbound.glob("*.csv")):
        dt = delivery_date or _default_delivery_date(path.name)
        results.append(load_file(path, dt))
    return results


def _default_delivery_date(name: str) -> str:
    """Batches for business date D are delivered on D+1 (e.g. 20261128 -> 2026-11-29)."""
    try:
        d = datetime.strptime(name.split("_")[-1].split(".")[0], "%Y%m%d").date()
        return date.fromordinal(d.toordinal() + 1).isoformat()
    except ValueError:
        return datetime.now(timezone.utc).date().isoformat()
