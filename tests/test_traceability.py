"""The traceability matrix in docs/test_plan.md must point at real tests and cover every story and incident."""
import re
from pathlib import Path

from triage_lab import backlog

ROOT = Path(__file__).resolve().parent.parent
PLAN = (ROOT / "docs" / "test_plan.md").read_text(encoding="utf-8")
MATRIX = PLAN.split("## 6. Traceability matrix", 1)[1]


def test_matrix_references_real_tests():
    refs = set(re.findall(r"`(test_\w+\.py)::(test_\w+)`", MATRIX))
    assert len(refs) > 50
    for file, name in refs:
        src = (ROOT / "tests" / file).read_text(encoding="utf-8")
        assert re.search(rf"^def {name}\(", src, re.M), f"{file}::{name} not found"


def test_every_story_and_incident_is_traced():
    rows = {m.group(1): m.group(2) for m in re.finditer(r"^\| (US-\d\d|INC-\d{3}) \|(.*)$", MATRIX, re.M)}
    for s in backlog.stories():
        assert s["id"] in rows
        if s["status"].startswith("Done"):
            assert "::test_" in rows[s["id"]], s["id"]
    for i in range(1, 7):
        assert "::test_inc00%d_fault" % i in rows[f"INC-00{i}"]


def test_all_test_functions_are_traced():
    traced = set(re.findall(r"::(test_\w+)`", MATRIX))
    defined = {(f.name, n) for f in (ROOT / "tests").glob("test_*.py")
               for n in re.findall(r"^def (test_\w+)\(", f.read_text(encoding="utf-8"), re.M)}
    missing = sorted(f"{f}::{n}" for f, n in defined if n not in traced)
    assert missing == []
