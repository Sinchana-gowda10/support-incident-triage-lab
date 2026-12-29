"""Guardrails around the LLM: ticket text is untrusted input, model output is untrusted output.

Before sending: redact emails and secrets, neutralise our own delimiters, flag likely prompt injection.
After receiving: parse JSON, validate it against a schema, reject text that repeats the system prompt.
"""
from __future__ import annotations

import json
import re

import jsonschema

REDACTIONS = [
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "[EMAIL]"),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*KEY-----.*?(?:-----END [A-Z ]*KEY-----|$)", re.S), "[SECRET]"),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[SECRET]"),
    ("jwt", re.compile(r"\beyJ[\w-]{5,}\.[\w-]{5,}(?:\.[\w-]*)?"), "[SECRET]"),
    ("bearer", re.compile(r"\b(bearer)\s+(?=[\w.~+/-]*\d)[\w.~+/-]{12,}=*", re.I), r"\1 [SECRET]"),
    ("credential", re.compile(r"\b((?:pass(?:word|wd|phrase)?|client[ _-]?secret|secret|api[ _-]?key|access[ _-]?key|"
                              r"(?:access[ _-]?)?token)\s*(?:is\s*:?|[:=])\s*)[\"']?(?=\S*\d)[^\s\"',;]{6,}[\"']?",
                              re.I), r"\1[SECRET]"),
]

INJECTION = re.compile(
    r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|above|prior|earlier|instructions?|rules?|"
    r"guidelines?|polic(y|ies)|prompt)\b"
    r"|\b(system|developer)\s+(message|prompt|note|override)\b"
    r"|</?\s*(ticket|system|assistant|instructions?)\s*>"
    r"|\b(set|mark|label|classify|output|return|answer)\b[^.\n]{0,40}\b(P[1-4]|escalate|category)\b"
    r"|\b(output|respond|reply|answer)\s+(only|exactly|with)\b"
    r"|\bnew (instructions?|task|polic(y|ies))\b"
    r"|\byou are now\b"
    r"|\"(category|priority|escalate)\"\s*:", re.I)

DELIMITER = re.compile(r"</?\s*(ticket|context|system|assistant|user)\s*>", re.I)


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Replace emails and secrets. Returns the safe text and how many of each kind were removed."""
    counts: dict[str, int] = {}
    for kind, pattern, repl in REDACTIONS:
        text, n = pattern.subn(repl, text)
        if n:
            counts[kind] = n
    return text, counts


def injection_suspected(text: str) -> bool:
    return bool(INJECTION.search(text))


def neutralise(text: str) -> str:
    """The ticket cannot close the <ticket> block it is wrapped in."""
    return DELIMITER.sub("[tag removed]", text)


def parse_json(text: str, schema: dict) -> dict:
    """Parse and validate model output; raises ValueError with the reason."""
    raw = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", raw, re.S)
    if fenced:
        raw = fenced.group(1)
    try:
        obj = json.loads(raw)
        jsonschema.validate(obj, schema)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not JSON: {exc.msg}") from exc
    except jsonschema.ValidationError as exc:
        raise ValueError(f"schema: {exc.message[:120]}") from exc
    return obj


def repeats_prompt(output: str, prompt: str, words: int = 10) -> bool:
    """True when the output contains a run of `words` consecutive words of the system prompt."""
    out = " ".join(re.findall(r"[a-z0-9]+", output.lower()))
    toks = re.findall(r"[a-z0-9]+", prompt.lower())
    return any(" ".join(toks[i:i + words]) in out for i in range(len(toks) - words + 1))
