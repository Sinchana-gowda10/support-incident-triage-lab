"""The three LLM tasks: ticket triage, KB article drafts and escalation summaries.

Each task: redact -> retrieve top-k context -> fit the token budget -> call the model with a JSON
schema -> validate -> on any failure fall back to the v2 rules / templates. Results always carry
`path`: "llm", or "fallback" with `fallback_reason`.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache

from . import config, guardrails, llm, llm_client, retrieval

PROMPTS = config.ROOT / "prompts"
MAX_TICKET_CHARS = 2000
CATEGORIES = ["auth", "dates", "dupes", "submit", "exposure", "slow", "howto", "feature", "other"]

TRIAGE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["reason", "category", "priority", "escalate"],
    "properties": {"reason": {"type": "string", "minLength": 3, "maxLength": 240},
                   "category": {"type": "string", "enum": CATEGORIES},
                   "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]},
                   "escalate": {"type": "boolean"}}}
_LINE = {"type": "string", "minLength": 5, "maxLength": 400}
KB_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["symptom", "cause", "resolution", "tier1"],
    "properties": {"symptom": _LINE, "cause": _LINE,
                   "resolution": {"type": "array", "items": _LINE, "minItems": 1, "maxItems": 3},
                   "tier1": {"type": "array", "items": _LINE, "minItems": 1, "maxItems": 3}}}
ESCALATION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["summary", "impact", "first_check"],
    "properties": {"summary": _LINE, "impact": _LINE, "first_check": _LINE}}


# Which priorities each category may have (docs/sla-policy.md). Business rules live in code: the model
# judges what the ticket is about, it does not get to overrule the policy, and neither does the ticket.
POLICY = {"auth": ("P2", "P3"), "dates": ("P2", "P3"), "dupes": ("P1",), "submit": ("P3",), "exposure": ("P1",),
          "slow": ("P3",), "howto": ("P4",), "feature": ("P4",), "other": ("P1", "P2", "P3", "P4")}
AFTER_TICKET = "---after-ticket---"


def token_budget() -> int:
    return int(os.environ.get("LLM_TOKEN_BUDGET", "2600"))


@lru_cache(maxsize=32)
def prompt(task: str, version: str | None = None) -> tuple[str, str]:
    """(version, system prompt). The active version is set in prompts/active.json."""
    version = version or json.loads((PROMPTS / "active.json").read_text(encoding="utf-8"))[task]
    return version, (PROMPTS / task / f"{version}.md").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=1)
def fewshot() -> tuple[dict, ...]:
    lines = (PROMPTS / "fewshot" / "triage.jsonl").read_text(encoding="utf-8").splitlines()
    return tuple(json.loads(x) for x in lines if x.strip())


def _used(messages: list[dict]) -> int:
    return sum(llm_client.estimate_tokens(m["content"]) for m in messages)


def _call(messages: list[dict], schema: dict, task: str, max_tokens: int) -> tuple[dict, llm_client.Reply]:
    """Call the model; when the JSON does not validate, ask once more with the error."""
    reply = llm_client.chat(messages, schema=schema, task=task, max_tokens=max_tokens)
    try:
        return guardrails.parse_json(reply.text, schema), reply
    except ValueError as exc:
        retry = [*messages, {"role": "assistant", "content": reply.text[:600]},
                 {"role": "user", "content": f"That was not valid ({exc}). Return only the corrected JSON."}]
        second = llm_client.chat(retry, schema=schema, task=task, max_tokens=max_tokens)
        second.prompt_tokens += reply.prompt_tokens
        second.completion_tokens += reply.completion_tokens
        second.latency_ms += reply.latency_ms
        second.attempts += reply.attempts
        return guardrails.parse_json(second.text, schema), second


def _meta(reply: llm_client.Reply | None, version: str) -> dict:
    if reply is None:
        return {"model": llm_client.model_name(), "prompt_version": version, "tokens": 0, "attempts": 0}
    return {"model": reply.model, "prompt_version": version, "prompt_tokens": reply.prompt_tokens,
            "completion_tokens": reply.completion_tokens,
            "tokens": reply.prompt_tokens + reply.completion_tokens, "attempts": reply.attempts}


# --------------------------------------------------------------------------
# 1. ticket triage
# --------------------------------------------------------------------------
def _wrap_ticket(text: str) -> str:
    return f"<ticket>\n{text}\n</ticket>"


def triage_messages(safe_text: str, version: str | None = None) -> tuple[list[dict], dict]:
    """System prompt, few-shot turns, then retrieved context + ticket, inside the token budget."""
    ver, system = prompt("triage", version)
    system, _, reminder = (x.strip() for x in system.partition(AFTER_TICKET))
    messages = [{"role": "system", "content": system}]
    if ver != "v1":     # v1 is the zero-shot prompt without context, kept for comparison
        for ex in fewshot():
            messages += [{"role": "user", "content": _wrap_ticket(ex["ticket"])},
                         {"role": "assistant", "content": json.dumps(ex["answer"])}]
    text = guardrails.neutralise(safe_text)[:MAX_TICKET_CHARS]
    hits = [] if ver == "v1" else retrieval.top_k(text)
    ending = _wrap_ticket(text) + (f"\n\n{reminder}" if reminder else "")
    used = _used(messages) + llm_client.estimate_tokens(ending)
    lines, refs, dropped = [], [], 0
    for h in hits:                       # best match first, so the weakest context is what gets dropped
        line = (f"- past ticket, category {h.label}: {h.text}" if h.kind == "ticket"
                else f"- help article {h.ref}: {h.text[:200]}")
        cost = llm_client.estimate_tokens(line)
        if used + cost > token_budget():
            dropped += 1
            continue
        used += cost
        lines.append(line)
        refs.append({"ref": h.ref, "score": h.score})
    context = "Similar items from our history (may be unrelated):\n" + "\n".join(lines) + "\n\n" if lines else ""
    messages.append({"role": "user", "content": context + ending})
    return messages, {"context": refs, "context_dropped": dropped, "estimated_prompt_tokens": used}


def rules_triage(text: str) -> dict:
    """The v2 keyword / TF-IDF classifier. Escalation follows sla-policy.md: P1 and P2."""
    from .tickets import triage
    t = triage.classify(text)
    return {"category": t.category, "priority": t.priority, "escalate": t.priority in ("P1", "P2"), "reason": t.rule}


def apply_policy(out: dict) -> tuple[dict, list[str]]:
    """Force the priority into the range of its category and escalate P1 / P2. Lists what was changed."""
    allowed, fixed, notes = POLICY[out["category"]], dict(out), []
    if out["priority"] not in allowed:
        fixed["priority"] = allowed[0] if out["priority"] < allowed[0] else allowed[-1]
        notes.append(f"priority {out['priority']} -> {fixed['priority']}")
    if out["escalate"] != (fixed["priority"] in ("P1", "P2")):
        fixed["escalate"] = not out["escalate"]
        notes.append(f"escalate {out['escalate']} -> {fixed['escalate']}")
    return fixed, notes


def triage_ticket(text: str, version: str | None = None) -> dict:
    safe, redacted = guardrails.redact(text)
    ver = prompt("triage", version)[0]
    base = {"redacted": redacted, "injection_suspected": guardrails.injection_suspected(text)}
    try:
        messages, ctx = triage_messages(safe, version)
        out, reply = _call(messages, TRIAGE_SCHEMA, "triage", 160)
        if guardrails.repeats_prompt(out["reason"], messages[0]["content"]):
            raise ValueError("reason repeats the system prompt")
        if len(out["reason"].split()) < 3:
            raise ValueError("reason is not a sentence")
        model_output, (out, corrections) = dict(out), apply_policy(out)
        out["reason"] = " ".join(guardrails.redact(out["reason"])[0].split())
        return {**out, "path": "llm", "model_output": model_output, "policy_corrections": corrections,
                **base, **ctx, **_meta(reply, ver)}
    except (llm_client.LLMError, ValueError) as exc:
        return {**rules_triage(text), "path": "fallback", "fallback_reason": str(exc)[:200], **base, **_meta(None, ver)}


# --------------------------------------------------------------------------
# 2. KB article drafts, grounded in one incident's records
# --------------------------------------------------------------------------
KB_SECTIONS = ("Symptom", "Impact", "Root cause", "Workaround", "Permanent fix", "Validation")
NOT_PUBLIC = re.compile(r"\b(tier 1|tier 2|runbook|route to)\b", re.I)


def kb_context(src: dict) -> str:
    """The incident's own records, most useful section first, cut to the token budget."""
    from . import kbgen
    inc, chg = src["inc"], src["chg"]
    parts = [f"Incident {src['incident']}: {inc['title']}",
             "\n".join(f"{k}: {v}" for k, v in inc["fields"].items() if k in ("Priority", "Category", "Status"))]
    parts += [f"{name}:\n{body}" for name in KB_SECTIONS if (body := kbgen.section(inc, name))]
    if chg:
        parts.append(f"Change {src['change_id']}:\n{kbgen.section(chg, 'Description')}")
    budget, kept = token_budget() - 600, []
    for p in parts:
        cost = llm_client.estimate_tokens(p)
        if cost > budget:
            continue
        budget -= cost
        kept.append(p)
    return "\n\n".join(kept)


def render_kb(src: dict, d: dict, model: str, version: str) -> str:
    from . import kbgen
    n, inc = src["incident"][-3:], src["inc"]
    title = re.sub(r"\s*\([^)]*\)", "", inc["title"])
    applies = kbgen.APPLIES.get(inc["fields"].get("Category", ""), "MobilityTrack")
    return "\n".join([
        f'# KB-{n} - "{title}"', "", f"**Applies to:** {applies}. **Related incident:** {src['incident']}.", "",
        f"_Draft written by a language model ({model}, prompt kb_draft {version}) from {src['incident']} and "
        f"{src['change_id'] or 'no change record'}. Review before publishing._", "",
        "## Symptom", d["symptom"], "", "## Cause in plain language", d["cause"], "",
        "## Resolution", *[f"* {x}" for x in d["resolution"]], "",
        "## Tier 1: resolve or route at first contact", *[f"{i}. {x}" for i, x in enumerate(d["tier1"], 1)], ""])


def _kb_problems(d: dict, source: str) -> list[str]:
    text = " ".join([d["symptom"], d["cause"], *d["resolution"], *d["tier1"]])
    problems = [f"'{f}' is not in the records" for f in sorted(llm.facts(text) - llm.facts(source))]
    if NOT_PUBLIC.search(" ".join([d["symptom"], d["cause"], *d["resolution"]])):
        problems.append("customer sections mention internal routing")
    return problems


def draft_kb(src: dict, version: str | None = None) -> dict:
    """LLM draft of a KB article, or the v2 template when the model fails or adds unsupported facts."""
    from . import kbgen
    ver, system = prompt("kb_draft", version)
    source = kbgen.source_text(src)
    reply = None
    try:
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": f"<records>\n{guardrails.redact(kb_context(src))[0]}\n</records>"}]
        out, reply = _call(messages, KB_SCHEMA, "kb_draft", 500)
        problems = _kb_problems(out, source)
        if problems:                    # one repair attempt, then the template
            messages += [{"role": "assistant", "content": json.dumps(out)},
                         {"role": "user", "content": "Correct these problems and return the JSON again: "
                                                     + "; ".join(problems[:6])}]
            first = reply
            out, reply = _call(messages, KB_SCHEMA, "kb_draft", 500)
            reply.prompt_tokens += first.prompt_tokens
            reply.completion_tokens += first.completion_tokens
            reply.latency_ms += first.latency_ms
            reply.attempts += first.attempts
            problems = _kb_problems(out, source)
        if problems:
            raise ValueError("guardrail: " + "; ".join(problems[:6]))
        return {"path": "llm", "text": render_kb(src, out, reply.model, ver), "claims": claims(out),
                "latency_ms": reply.latency_ms, **_meta(reply, ver)}
    except (llm_client.LLMError, ValueError) as exc:
        return {"path": "fallback", "fallback_reason": str(exc)[:300], "text": kbgen.draft_kb(src),
                "latency_ms": reply.latency_ms if reply else 0, **_meta(reply, ver)}


def claims(d: dict) -> list[str]:
    return [s for part in (d["symptom"], d["cause"], *d["resolution"], *d["tier1"]) for s in sentences(part)]


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"`])", " ".join(text.split())) if len(s.split()) >= 3]


# --------------------------------------------------------------------------
# 3. escalation summary for the on-call engineer
# --------------------------------------------------------------------------
def _escalation_template(t: dict) -> dict:
    who = t.get("firm") or "A customer"
    return {"summary": f"{who} reported: {guardrails.redact(t['text'])[0][:200]}",
            "impact": f"Priority {t['priority']} ({t['product_area']}) under docs/sla-policy.md.",
            "first_check": (f"Compare with docs/incidents/{t['incident']}.md." if t.get("incident")
                            else "Search the request logs for the time the customer reported.")}


def escalation_summary(t: dict, version: str | None = None) -> dict:
    from . import kbgen
    ver, system = prompt("escalation", version)
    try:
        text = guardrails.neutralise(guardrails.redact(t["text"])[0])[:MAX_TICKET_CHARS]
        record = ""
        if t.get("incident"):
            inc = kbgen.sources(t["incident"])["inc"]
            record = "\n".join([f"{t['incident']}: {inc['title']}", f"Root cause: {kbgen.section(inc, 'Root cause')}",
                                f"Fix: {kbgen.section(inc, 'Permanent fix')}"])[:1500]
        facts = (f"Ticket {t['id']}, firm {t.get('firm') or 'unknown'}, priority {t['priority']}, "
                 f"category {t['category']} ({t['product_area']})")
        user = (f"Triage result: {facts}\n\nMatched incident record (possible cause):\n{record or 'none'}\n\n"
                + _wrap_ticket(text))
        out, reply = _call([{"role": "system", "content": system}, {"role": "user", "content": user}],
                           ESCALATION_SCHEMA, "escalation", 260)
        extra = sorted(llm.facts(" ".join(out.values())) - llm.facts(user))
        if extra:
            raise ValueError(f"unsupported facts: {', '.join(extra[:5])}")
        return {**out, "path": "llm", **_meta(reply, ver)}
    except (llm_client.LLMError, ValueError, FileNotFoundError) as exc:
        return {**_escalation_template(t), "path": "fallback", "fallback_reason": str(exc)[:200], **_meta(None, ver)}
