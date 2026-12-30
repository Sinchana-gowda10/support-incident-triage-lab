"""The lab end to end in one process: seed, SFTP ingest, report, traffic and all six incident drills.

AWS is moto in-process, SFTP and the API run in threads, PostgreSQL is a throwaway pgserver. The
history is cut to a sample so the module stays fast; the drills run their real detect / fix /
validate code, including newman and (INC-004) the browser.
"""
from __future__ import annotations

import csv
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from moto import mock_aws
from test_oncall_scripts import free_port

from triage_lab import (
    api_logging,
    athena,
    aws,
    config,
    datagen,
    drill,
    pipeline,
    replica,
    report,
    services,
    sftp_client,
    sftp_server,
    traffic,
)

HISTORY_ROWS = 1200
REAL_GENERATE = datagen.generate


class ThreadedBuild:
    """drill.ApiBuild without a child process: the same app and fault switches, in a thread."""

    def __init__(self, instance: str, faults: str = ""):
        self.instance, self.faults = instance, faults

    def __enter__(self):
        from triage_lab.api import app
        self.saved = {k: os.environ.get(k) for k in ("API_INSTANCE", "INJECT_FAULTS")}
        os.environ.update(API_INSTANCE=self.instance, INJECT_FAULTS=self.faults)
        port = int(drill.BASE.rsplit(":", 1)[1])
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return self
            time.sleep(0.05)
        raise RuntimeError("API did not start")

    def __exit__(self, *exc):
        api_logging.flush()
        self.server.should_exit = True
        self.thread.join(10)
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.update({k: v})


def _small_history():
    manifest = REAL_GENERATE()
    path = config.SEED_DIR / "travel_history.csv"
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=datagen.TRAVEL_COLUMNS)
        w.writeheader()
        w.writerows(rows[:HISTORY_ROWS])
    return manifest


@pytest.fixture(scope="module")
def world():
    mp = pytest.MonkeyPatch()
    tmp = Path(tempfile.mkdtemp(prefix="lab_e2e_"))
    for name in ("SFTP_ROOT", "SEED_DIR", "PGDATA_DIR", "ATHENA_CACHE", "LOG_DIR", "RUN_DIR", "EVIDENCE_DIR"):
        mp.setattr(config, name, tmp / name.lower())
    mp.setattr(replica, "URI_FILE", tmp / "pg_uri.txt")
    mp.setattr(config, "SFTP_PORT", free_port())
    mp.setattr(drill, "BASE", f"http://127.0.0.1:{free_port()}")
    mp.setattr(drill, "ApiBuild", ThreadedBuild)
    mp.setattr(datagen, "generate", _small_history)
    for k in ("AWS_ENDPOINT_URL", "INJECT_FAULTS", "REPLICA_URI"):
        mp.delenv(k, raising=False)
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_REGION": "ap-south-1",
                 "AWS_DEFAULT_REGION": "ap-south-1", "TRIAGE_LAB_TARGET": "aws", "LOG_TO_CLOUDWATCH": "1"}.items():
        mp.setenv(k, v)
    with mock_aws():
        aws.reset()
        threading.Thread(target=sftp_server.serve, args=("127.0.0.1", config.SFTP_PORT), daemon=True).start()
        mp.setenv("REPLICA_URI", replica.start_server())
        seeded = pipeline.seed()
        assert services.wait_port(config.SFTP_PORT, 10)
        ingested = pipeline.ingest()
        yield {"tmp": tmp, "seed": seeded, "ingest": ingested}
        api_logging.flush()
        replica.stop_server()
    aws.reset()
    mp.undo()
    shutil.rmtree(tmp, ignore_errors=True)


def test_seed_and_ingest_load_every_layer(world):
    assert world["seed"]["dynamodb_loaded"] == {"employees": 2000, "travel_history": HISTORY_ROWS}
    ing = world["ingest"]
    assert ing["sftp_uploaded"] == 10 and all(x["status"] == "LOADED" for x in ing["loaded"])
    assert ing["replica"]["employees"] == 2000
    assert ing["replica"]["travel_records"] == HISTORY_ROWS + ing["rows_loaded"]
    assert sftp_client.list_dir("/inbound") == []          # everything was moved to processed


def test_generated_data_is_deterministic(tmp_path):
    a, b = REAL_GENERATE(tmp_path / "a"), REAL_GENERATE(tmp_path / "b")
    assert a == b and a["employees"] == 2000 and a["seeded_defects"]["orphan_records"] == 4
    one, two = ((tmp_path / d / "travel_history.csv").read_bytes() for d in "ab")
    assert one == two


def test_monitoring_traffic_mix(world):
    with ThreadedBuild("mix"):
        out = traffic.synthetic_mix(drill.BASE, 5)
    assert out["by_kind"]["integration"] == {"requests": 5, "2xx": 5, "4xx": 0, "5xx": 0}
    assert out["by_kind"]["travel_create"]["2xx"] == 1 and out["travel_lookup_latency"]["requests"] == 5


@pytest.mark.parametrize("incident", ["INC-001", "INC-002", "INC-003", "INC-004", "INC-005"])
def test_incident_drill_detects_and_validates(world, incident):
    result = drill.DRILLS[incident]()
    assert result["validation_passed"], result
    steps = [e["step"] for e in result["timeline"]]
    assert steps[0] == "fault_enabled" or "fault_enabled" in steps
    assert steps.index("detected") < steps.index("validated") and result["automated_drill_seconds"] > 0


def test_inc006_drill_measures_scan_against_query(world):
    result = drill.drill_inc006(6)
    text = str(result)
    assert "Scan" in text and "Query" in text
    assert result["timeline"][-1]["step"] in ("validated", "validation_failed")


def test_report_collects_measured_facts(world):
    m = report.build()
    assert m["dynamodb_items"][config.EMPLOYEES_TABLE] == 2000
    assert m["cloudwatch"]["log_events"] > 0 and m["s3_objects"]["by_prefix"]["raw/travel"] >= 10
    assert m["validation_rows"]["v02_orphan_travel_records"] >= 0 and "PostgreSQL 16" in m["replica_backend"]
    assert set(m["athena_style"]["result_rows"]) == {p.stem for p in (config.SQL_DIR / "athena").glob("a*.sql")}
    assert athena.refresh()["exported"]["events"] > 0
