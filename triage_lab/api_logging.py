"""Structured JSON request logs -> local file (logs/) and CloudWatch Logs.

CloudWatch shipping runs on a background thread that batches events every
second, so request latency is not affected by PutLogEvents calls.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import socket
import threading
import time
from datetime import datetime, timezone

from . import aws, config

_queue: "queue.Queue[dict]" = queue.Queue()
_file_lock = threading.Lock()
_shipper: threading.Thread | None = None
_stop = threading.Event()


def instance_name() -> str:
    return os.environ.get("API_INSTANCE", "main")


def stream_name() -> str:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"{day}/{instance_name()}/{socket.gethostname()}-{os.getpid()}"


def _log_file():
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    return config.LOG_DIR / f"api_{instance_name()}.jsonl"


def cloudwatch_enabled() -> bool:
    return os.environ.get("LOG_TO_CLOUDWATCH", "1") == "1"


def emit(record: dict) -> None:
    record.setdefault("ts", datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    record.setdefault("instance", instance_name())
    line = json.dumps(record, separators=(",", ":"), default=str)
    with _file_lock:
        with open(_log_file(), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    if cloudwatch_enabled():
        _ensure_shipper()
        _queue.put({"timestamp": int(time.time() * 1000), "message": line})


def _ensure_shipper() -> None:
    global _shipper
    if _shipper is None or not _shipper.is_alive():
        _shipper = threading.Thread(target=_ship_loop, name="cw-shipper", daemon=True)
        _shipper.start()
        atexit.register(flush)


def _drain() -> list[dict]:
    events = []
    while not _queue.empty() and len(events) < 5000:
        events.append(_queue.get_nowait())
    return events


def _send(events: list[dict], stream: str) -> None:
    if not events:
        return
    logs = aws.client("logs")
    try:
        logs.create_log_stream(logGroupName=config.LOG_GROUP, logStreamName=stream)
    except logs.exceptions.ResourceAlreadyExistsException:
        pass
    except logs.exceptions.ResourceNotFoundException:
        logs.create_log_group(logGroupName=config.LOG_GROUP)
        logs.create_log_stream(logGroupName=config.LOG_GROUP, logStreamName=stream)
    events.sort(key=lambda e: e["timestamp"])
    logs.put_log_events(logGroupName=config.LOG_GROUP, logStreamName=stream, logEvents=events)


def _ship_loop() -> None:
    stream = stream_name()
    while not _stop.is_set():
        time.sleep(1.0)
        try:
            _send(_drain(), stream)
        except Exception as exc:  # never break the API because logging failed
            with _file_lock, open(config.LOG_DIR / "shipper_errors.log", "a", encoding="utf-8") as fh:
                fh.write(f"{datetime.now(timezone.utc).isoformat()} {exc!r}\n")


def flush() -> None:
    if cloudwatch_enabled():
        try:
            _send(_drain(), stream_name())
        except Exception:
            pass
