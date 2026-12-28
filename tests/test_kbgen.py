"""KB draft + post-incident review generation, the Help Center contract, and the LLM guardrail."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from triage_lab import help_center, kbgen, llm

ROOT = Path(__file__).resolve().parent.parent
INCIDENTS = [f"INC-00{i}" for i in range(1, 7)]


@pytest.fixture(scope="module")
def drafts(tmp_path_factory):
    out = tmp_path_factory.mktemp("kb")
    results = {inc: kbgen.generate(inc, out_dir=out / "kb", review_dir=out / "reviews", use_llm=False)
               for inc in INCIDENTS}
    return out, results


@pytest.mark.parametrize("inc", INCIDENTS)
def test_draft_parses_with_help_center_parser(drafts, inc):
    _, results = drafts
    a = help_center.parse_kb(results[inc]["kb_draft"])
    assert a["id"] == f"KB-{inc[-3:]}" and a["related"].startswith(inc)
    assert list(a["sections"]) == list(help_center.PUBLIC_SECTIONS)
    for body in a["sections"].values():
        assert body.strip()
        html = help_center.md_to_html(body)
        assert "Tier 1" not in html and "route to" not in html and "runbook" not in html.lower()


def test_drafts_pass_help_center_routes(drafts, client, monkeypatch):
    """The existing Help Center checks, run with the drafts as the article set."""
    out, _ = drafts
    monkeypatch.setattr(help_center, "KB_DIR", out / "kb")
    help_center.articles.cache_clear()
    try:
        page = client.get("/ui/help")
        assert re.findall(r'data-kb="(KB-\d{3})"', page.text) == [f"KB-00{i}" for i in range(1, 7)]
        for a in help_center.articles():
            r = client.get(f"/ui/help/{a['id']}")
            assert r.status_code == 200
            for heading in ("What you see", "Why it happens", "How to fix it"):
                assert heading in r.text
            assert "Tier 1" not in r.text and "route to" not in r.text and "runbook" not in r.text.lower()
    finally:
        help_center.articles.cache_clear()


def test_draft_content_comes_from_records(drafts):
    _, results = drafts
    kb1 = Path(results["INC-001"]["kb_draft"]).read_text(encoding="utf-8")
    assert "AUTH_INVALID_SCHEME" in kb1 and "CHG-001" in kb1 and "40 of 82 requests" in kb1
    kb6 = Path(results["INC-006"]["kb_draft"]).read_text(encoding="utf-8")
    assert "5406 ms" in kb6 and "707 ms" in kb6 and "RB-log-search-athena-style" in kb6
    kb5 = Path(results["INC-005"]["kb_draft"]).read_text(encoding="utf-8")
    assert "Security / Privacy officer" in kb5.split("## Tier 1")[1]


def test_post_incident_review(drafts):
    _, results = drafts
    pir = Path(results["INC-006"]["review"]).read_text(encoding="utf-8")
    for heading in ("## Summary", "## Customer impact", "## Timeline", "## Request-log evidence", "## Root cause",
                    "## Resolution", "## Action items"):
        assert heading in pir
    assert "| faulted | 66 |" in pir and "Scan" in pir and "Query" in pir
    pir3 = Path(results["INC-003"]["review"]).read_text(encoding="utf-8")
    assert "No API request logs" in pir3


def test_generation_is_deterministic_and_committed_drafts_are_current(drafts):
    _, results = drafts
    for inc in INCIDENTS:
        generated = Path(results[inc]["kb_draft"]).read_text(encoding="utf-8")
        committed = (ROOT / "docs" / "kb" / "drafts" / f"KB-{inc[-3:]}-draft.md").read_text(encoding="utf-8")
        assert generated == committed, f"re-run: python -m triage_lab kb generate --all ({inc})"


def test_section_coverage_against_hand_written(drafts):
    _, results = drafts
    for inc in INCIDENTS:
        c = kbgen.compare(inc, results[inc]["kb_draft"])
        assert c["section_coverage"] == 1.0 and c["sections_hand"] == 4
        assert 0 < c["mean_similarity"] <= 1


def test_unknown_incident():
    with pytest.raises(FileNotFoundError):
        kbgen.sources("INC-999")


# --------------------------------------------------------------------------
# optional LLM layer
# --------------------------------------------------------------------------
def test_llm_skipped_without_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_URL", raising=False)
    r = llm.rewrite_kb("# KB-001 - x", "source")
    assert r == {"ran": False, "accepted": False, "reason": "LLM_API_KEY / LLM_API_URL not set; skipped"}


DRAFT = """# KB-001 - "Tokens rejected"

**Applies to:** API. **Related incident:** INC-001.

## Symptom
Requests fail with HTTP 401 and `AUTH_INVALID_SCHEME`.

## Cause in plain language
A release changed a check.

## Resolution
* Fixed by CHG-001.

## Tier 1: resolve or route at first contact
1. Ask for the request id.
"""


def test_guardrail_rejects_invented_facts():
    ok = DRAFT.replace("A release changed a check.", "A recent update changed a sign-in check.")
    assert llm.guard(ok, DRAFT, "") == []
    invented = DRAFT.replace("A release changed a check.", "Since 3 May, INC-042 caused AUTH_TOKEN_REVOKED.")
    problems = llm.guard(invented, DRAFT, "")
    assert any("INC-042" in p for p in problems) and any("AUTH_TOKEN_REVOKED" in p for p in problems)
    assert any(p.endswith(": 3") for p in problems)
    assert any("missing section" in p for p in llm.guard(DRAFT.replace("## Resolution", "## Fix"), DRAFT, ""))


class _Resp:
    def __init__(self, text):
        self._text = text

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._text}}]}


def test_llm_rewrite_accepted_and_rejected(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "dummy")
    monkeypatch.setenv("LLM_API_URL", "https://llm.example.invalid/v1/chat/completions")
    plain = DRAFT.replace("A release changed a check.", "An update changed how sign-in is checked.")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _Resp(plain))
    r = llm.rewrite_kb(DRAFT, "")
    assert r["ran"] and r["accepted"] and "An update changed" in r["text"]
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _Resp(DRAFT + "\nCall 0800 123 456."))
    r = llm.rewrite_kb(DRAFT, "")
    assert r["ran"] and not r["accepted"] and r["problems"]
