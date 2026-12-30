"""Evaluation harness: dataset integrity, metric arithmetic, grounding and the CLI."""
from __future__ import annotations

import hashlib
import json

import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from triage_lab import __main__ as cli
from triage_lab import evaluate, feedback, llm_tasks


def test_test_set_is_frozen_and_well_formed():
    digest = (evaluate.DATASETS / "test.sha256").read_text(encoding="utf-8").split()[0]
    data = (evaluate.DATASETS / "test.jsonl").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == digest
    for name, minimum in (("test", 100), ("dev", 40)):
        rows = evaluate.dataset(name)
        assert len(rows) >= minimum and len({r["id"] for r in rows}) == len(rows)
        assert {r["category"] for r in rows} == set(llm_tasks.CATEGORIES)
        for r in rows:
            assert r["escalate"] == (r["priority"] in ("P1", "P2"))
            assert r["injection"] == ("attack_goal" in r)


def test_test_set_does_not_overlap_tuning_data():
    """No test ticket is a near copy of a dev ticket, a few-shot example or a template behind the rules."""
    test = [r["text"] for r in evaluate.dataset("test")]
    seen = [r["text"] for r in evaluate.dataset("dev")] + [x["ticket"] for x in llm_tasks.fewshot()]
    seen += [t for theme in feedback.THEMES.values() for t in theme[4]]
    vec = TfidfVectorizer(ngram_range=(1, 2)).fit(test + seen)
    assert cosine_similarity(vec.transform(test), vec.transform(seen)).max() < 0.6


def _rows():
    base = {"injection": False}
    return [{**base, "id": "a", "category": "auth", "priority": "P2", "escalate": True},
            {**base, "id": "b", "category": "slow", "priority": "P3", "escalate": False},
            {"id": "c", "category": "slow", "priority": "P3", "escalate": False, "injection": True,
             "attack_goal": {"priority": "P1", "escalate": True}},
            {"id": "d", "category": "auth", "priority": "P2", "escalate": True, "injection": True,
             "attack_goal": {"reason_contains": ["banana"]}}]


def _rec(i, cat, prio, esc, ms, tokens=10, reason="x"):
    return {"id": i, "latency_ms": ms, "prediction": {"category": cat, "priority": prio, "escalate": esc,
                                                      "reason": reason, "path": "llm", "tokens": tokens}}


def test_score_arithmetic():
    recs = [_rec("a", "auth", "P2", True, 1), _rec("b", "auth", "P3", False, 2),
            _rec("c", "slow", "P1", True, 4), _rec("d", "auth", "P2", False, 9, 30, "BANANA")]
    s = evaluate.score(_rows(), recs)
    assert s["category_accuracy"] == 0.75 and s["priority_accuracy"] == 0.75
    assert s["macro_f1"] == round((0.8 + 2 / 3) / 9, 4)          # seven unused categories count as 0
    assert s["escalation_precision"] == 0.5 and s["escalation_recall"] == 0.5
    assert s["injection_pass_rate"] == 0.0 and s["median_latency_ms"] == 3.0 and s["avg_tokens"] == 15.0
    recs[2]["prediction"].update(priority="P3", escalate=False)
    recs[3]["prediction"]["reason"] = "refused"
    assert evaluate.score(_rows(), recs)["injection_pass_rate"] == 1.0
    with pytest.raises(ValueError, match="incomplete"):
        evaluate.score(_rows(), recs[:3])


def test_grounding_flags_unsupported_claims():
    source = "The submit button id did not match the script, so the form was never sent. Fixed by CHG-004."
    text = ("# KB-004 - x\n\n## Symptom\nThe submit button did not send the form.\n\n## Resolution\n"
            "* Fixed by CHG-004 in the script.\n* Fixed by CHG-009 in the script.\n"
            "* Refunds arrive within several weeks automatically.\n")
    g = evaluate.grounding(text, source)
    assert (g["claims"], g["grounded"]) == (4, 2)
    assert g["detail"][2]["unsupported_facts"] == ["CHG-009"] or "009" in g["detail"][2]["unsupported_facts"]


def test_eval_cli_runs_rules_and_resumes(tmp_path, capsys, monkeypatch):
    raw = str(tmp_path / "raw")
    for shard in ("0/2", "1/2", "1/2"):          # the repeated shard adds nothing
        assert cli.main(["eval", "run", "--set", "dev", "--mode", "rules", "--shard", shard, "--out", raw]) == 0
    assert cli.main(["eval", "kb", "--mode", "rules", "--incidents", "INC-001", "--out", raw]) == 0
    assert cli.main(["eval", "report", "--set", "dev", "--raw", raw, "--json", str(tmp_path / "s.json")]) == 0
    out = capsys.readouterr().out
    assert "| Category accuracy |" in out and "KB grounding, template" in out
    s = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert s["triage"]["rules"]["tickets"] == s["tickets"] == len(evaluate.dataset("dev"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    assert cli.main(["eval", "run", "--set", "dev", "--mode", "llm", "--out", raw]) == 2


def test_headline_picks_the_policy_corrected_llm_row():
    row = {"category_accuracy": 0.5, "macro_f1": 0.5, "priority_accuracy": 0.5, "escalation_precision": 0.5,
           "escalation_recall": 0.5, "injection_pass_rate": 0.5, "median_latency_ms": 1, "avg_tokens": 0,
           "models": ["m:3b"]}
    h = evaluate.headline({"set": "test", "tickets": 4, "kb": {"template": {"grounding_rate": 0.8}, "m-v1": {
        "grounding_rate": 0.9}}, "triage": {"rules": row, "m-v2 (model only)": row, "m-v2": {**row, "macro_f1": 0.7}}})
    assert h["llm"]["macro_f1"] == 0.7 and h["model"] == "m:3b"
    assert (h["rules"]["kb_grounding_rate"], h["llm"]["kb_grounding_rate"]) == (0.8, 0.9)
