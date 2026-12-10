"""INC-003 regression: the SFTP batch loader is idempotent."""
from boto3.dynamodb.conditions import Attr

from triage_lab import aws, config, loader

BATCH = (
    "booking_ref,firm_id,employee_id,country,start_date,end_date,purpose\n"
    "BK1,ALD,E00001,SG,2026-08-01,2026-08-20,client meeting\n"
    "BK2,ALD,E00003,US,2026-09-01,2026-09-03,conference\n"
    "BK3,ALD,E00003,XX,2026-09-05,2026-09-06,bad country\n"
)


def _drop(name: str, content: str = BATCH):
    inbound = config.SFTP_ROOT / "inbound"
    inbound.mkdir(parents=True, exist_ok=True)
    (inbound / name).write_text(content, encoding="utf-8")


def _rows_from(source_file: str) -> int:
    t = aws.table(config.TRAVEL_TABLE)
    return len(t.scan(FilterExpression=Attr("source_file").eq(source_file))["Items"])


def test_redelivered_file_is_skipped(lab):
    _drop("travel_batch_20261208.csv")
    first = loader.process_inbound("2026-12-09")
    _drop("travel_batch_20261208.csv")
    second = loader.process_inbound("2026-12-10")
    assert first[0]["status"] == "LOADED" and first[0]["rows_loaded"] == 2 and first[0]["rows_rejected"] == 1
    assert second[0]["status"] == "SKIPPED_DUPLICATE"
    assert _rows_from("travel_batch_20261208.csv") == 2
    reg = aws.table(config.FILE_REGISTRY_TABLE).get_item(Key={"sha256": first[0]["sha256"]})["Item"]
    assert int(reg["load_count"]) == 1 and int(reg["skipped_count"]) == 1
    keys = [o["Key"] for o in aws.client("s3").list_objects_v2(Bucket=config.BUCKET)["Contents"]]
    assert "raw/travel/dt=2026-12-09/travel_batch_20261208.csv" in keys
    assert "quarantine/travel/dt=2026-12-10/travel_batch_20261208.csv" in keys


def test_same_rows_in_renamed_file_do_not_duplicate(lab):
    _drop("travel_batch_20261208.csv")
    loader.process_inbound("2026-12-09")
    _drop("travel_batch_20261208_resend.csv", BATCH + "BK4,ALD,E00001,GB,2026-10-01,2026-10-02,x\n")
    loader.process_inbound("2026-12-10")  # new checksum, overlapping rows -> natural-key overwrite
    t = aws.table(config.TRAVEL_TABLE)
    sg = t.scan(FilterExpression=Attr("employee_id").eq("E00001") & Attr("start_date").eq("2026-08-01"))["Items"]
    assert len(sg) == 1


def test_inc003_fault_reproduces_duplicates(lab, monkeypatch):
    monkeypatch.setenv("INJECT_FAULTS", "INC-003")
    _drop("travel_batch_20261208.csv")
    loader.process_inbound("2026-12-09")
    _drop("travel_batch_20261208.csv")
    second = loader.process_inbound("2026-12-10")
    assert second[0]["status"] == "LOADED"
    assert _rows_from("travel_batch_20261208.csv") == 4
