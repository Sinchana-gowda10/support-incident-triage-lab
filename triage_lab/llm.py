"""Optional LLM rewrite of a KB draft into plainer language, behind a fact guardrail.

Enabled only when both LLM_API_KEY and LLM_API_URL are set (any OpenAI-compatible chat-completions
endpoint; LLM_MODEL optional). Without them the call is skipped and reported as not run.

Guardrail: the rewrite is rejected (and the deterministic draft kept) if it
- contains any number, record id (INC-001, CHG-003, KB-004, E00002 ...) or error code (AUTH_INVALID_SCHEME)
  that does not appear in the source records, or
- loses any of the Help Center sections, or no longer parses as a KB article.
"""
from __future__ import annotations

import os
import re

import requests

NUMBER = re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?")
RECORD_ID = re.compile(r"\b[A-Z]{1,5}-?\d{3,}\b")
ERROR_CODE = re.compile(r"\b[A-Z]{2,}(?:_[A-Z0-9]+)+\b")
REQUIRED_SECTIONS = ("## Symptom", "## Cause in plain language", "## Resolution", "## Tier 1")

PROMPT = ("Rewrite this support knowledge-base article in plainer, friendlier English for non-technical "
          "customers. Keep the exact markdown structure: the first line, the **Applies to:** line and every "
          "'## ' heading unchanged. Do not add any number, identifier, error code, date or fact that is not "
          "already in the article. Return only the article.\n\n")


def enabled() -> bool:
    return bool(os.environ.get("LLM_API_KEY") and os.environ.get("LLM_API_URL"))


def facts(text: str) -> set[str]:
    return set(NUMBER.findall(text)) | set(RECORD_ID.findall(text)) | set(ERROR_CODE.findall(text))


def guard(output: str, draft: str, source_text: str) -> list[str]:
    """Return the reasons to reject `output` (empty list = accepted)."""
    allowed = facts(draft) | facts(source_text)
    problems = [f"unsupported fact: {f}" for f in sorted(facts(output) - allowed)]
    problems += [f"missing section: {s}" for s in REQUIRED_SECTIONS if s not in output]
    if not re.match(r"#\s*KB-\d{3}\s*-", output.strip()):
        problems.append("first line is not a KB header")
    return problems


def rewrite_kb(draft: str, source_text: str, timeout: int = 60) -> dict:
    if not enabled():
        return {"ran": False, "accepted": False, "reason": "LLM_API_KEY / LLM_API_URL not set; skipped"}
    try:
        resp = requests.post(os.environ["LLM_API_URL"], timeout=timeout,
                             headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}",
                                      "Content-Type": "application/json"},
                             json={"model": os.environ.get("LLM_MODEL", "default"),
                                   "messages": [{"role": "user", "content": PROMPT + draft}], "temperature": 0})
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"].strip()
    except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
        return {"ran": True, "accepted": False, "reason": f"request failed: {type(exc).__name__}"}
    problems = guard(text, draft, source_text)
    if problems:
        return {"ran": True, "accepted": False, "reason": "guardrail rejected the rewrite", "problems": problems}
    return {"ran": True, "accepted": True, "reason": "rewrite passed the guardrail", "text": text + "\n"}
