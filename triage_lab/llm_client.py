"""Small client for any OpenAI-compatible chat-completions endpoint (Ollama by default).

Environment
  LLM_BASE_URL   e.g. http://127.0.0.1:11434/v1 (Ollama). Unset = the LLM layer is off.
  LLM_MODEL      model name (default: DEFAULT_MODEL)
  LLM_API_KEY    only for hosted providers; Ollama needs none
  LLM_TIMEOUT    seconds per request (default 300: CPU inference is slow)
  LLM_RETRIES    extra attempts after a failure (default 2)

Every call appends its token usage to logs/llm_usage.jsonl.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import requests

from . import config

DEFAULT_MODEL = "granite4:3b"
CHARS_PER_TOKEN = 3.6       # estimate used before sending; the server's own count is logged afterwards


class LLMError(RuntimeError):
    pass


@dataclass
class Reply:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    attempts: int


def enabled() -> bool:
    return bool(os.environ.get("LLM_BASE_URL", "").strip())


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODEL


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def log_usage(record: dict) -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    record = {"ts": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"), **record}
    with open(config.LOG_DIR / "llm_usage.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def chat(messages: list[dict], *, schema: dict | None = None, max_tokens: int = 300, task: str = "chat") -> Reply:
    """One completion with retries. Raises LLMError when every attempt fails."""
    base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise LLMError("LLM_BASE_URL not set")
    body: dict = {"model": model_name(), "messages": messages, "temperature": 0, "seed": 7, "max_tokens": max_tokens}
    if schema:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": task, "schema": schema, "strict": True}}
    headers = {"Content-Type": "application/json"}
    if os.environ.get("LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['LLM_API_KEY']}"
    timeout = float(os.environ.get("LLM_TIMEOUT", "300"))
    attempts = 1 + int(os.environ.get("LLM_RETRIES", "2"))
    error = "no attempt made"
    for attempt in range(1, attempts + 1):
        started = time.perf_counter()
        try:
            resp = requests.post(f"{base}/chat/completions", json=body, headers=headers, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            if not text or not text.strip():
                raise ValueError("empty completion")
            usage = data.get("usage") or {}
            reply = Reply(text=text.strip(), model=data.get("model", body["model"]),
                          prompt_tokens=int(usage.get("prompt_tokens", 0)),
                          completion_tokens=int(usage.get("completion_tokens", 0)),
                          latency_ms=round((time.perf_counter() - started) * 1000, 1), attempts=attempt)
            log_usage({"task": task, "model": reply.model, "prompt_tokens": reply.prompt_tokens,
                       "completion_tokens": reply.completion_tokens, "latency_ms": reply.latency_ms,
                       "attempts": attempt})
            return reply
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
            if attempt < attempts:
                time.sleep(min(2 ** attempt, 10) if attempts > 1 else 0)
    log_usage({"task": task, "model": body["model"], "error": error, "attempts": attempts})
    raise LLMError(error)
