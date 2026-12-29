"""`kb generate <incident-id>`: draft a KB article and a post-incident review from the records.

Sources, all read from the repository:
- the incident record      docs/incidents/INC-00N.md (header table + sections)
- the change record        docs/changes/CHG-00N.md
- the request logs         logs/api_drill-INC-00N-{faulted,fixed}.jsonl, or the committed copy in
                           evidence/v2/request_logs/ (INC-003 is a batch-load incident with no API logs)

Every sentence comes from a fixed template filled with facts from those sources, so the same
inputs always give the same draft. Drafts use the Help Center format (help_center.parse_kb) and
keep internal routing out of the three customer-facing sections.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from . import config, help_center, monitoring

DOCS = config.ROOT / "docs"
DRAFT_DIR = DOCS / "kb" / "drafts"
REVIEW_DIR = DOCS / "reviews"
# committed copy first, so a draft is the same on every machine
LOG_DIRS = (config.ROOT / "evidence" / "v2" / "request_logs", config.LOG_DIR)

# Incident "Category" -> plain-language cause template ({code}, {change}, {date} filled in)
CAUSE = {
    "Access / Authentication": "A release changed how the service checks the sign-in header sent with each request, "
                               "so some valid requests were refused{code}. Your credentials and tokens were not the "
                               "problem.",
    "Integration": "A release changed how the service reads the values your system sends, so records in a format we "
                   "had always accepted were rejected{code}. No data was lost: rejected records can be sent again.",
    "Data / Integration": "A data file delivered to us a second time was processed twice, so the same trips were "
                          "counted twice and day totals were too high.",
    "UI / Front-end": "A defect in the web page stopped the button from sending the form, so nothing was saved and "
                      "no message was shown.",
    "Access / Security": "A defect in the report did not limit the results to your own firm{code}. We treat this as "
                         "a security incident.",
    "Performance": "For each request the service read far more stored records than it needed, so responses became "
                   "slow as the amount of data grew.",
}
APPLIES = {
    "Access / Authentication": "MobilityTrack API integrations",
    "Integration": "partner and HR feeds sending travel records",
    "Data / Integration": "the days-in-country report and 183-day flags",
    "UI / Front-end": "the MobilityTrack web page",
    "Access / Security": "the days-in-country report",
    "Performance": "employee travel history in the web page and API",
}
RUNBOOK = {
    "Access / Authentication": "RB-api-401-triage",
    "Integration": "RB-cloudwatch-logs-triage",
    "Data / Integration": "RB-sftp-file-reprocess",
    "UI / Front-end": "RB-cloudwatch-logs-triage",
    "Access / Security": "RB-cloudwatch-logs-triage",
    "Performance": "RB-log-search-athena-style",
}
AFTER_FIX = {
    "Access / Authentication": "Retry the failed calls; they will now succeed.",
    "Integration": "Send the rejected records again; they will now be accepted.",
    "Data / Integration": "Day totals and 183-day flags shown after the fix are correct.",
    "UI / Front-end": "Reload the page and submit the form again.",
    "Access / Security": "Reports now show only your own firm's employees.",
    "Performance": "Travel history now loads at normal speed; no action is needed.",
}
INTERNAL = re.compile(r"\b(sql|replica|dynamodb|sync|route|tier|runbook|503|deploy|devtools|loader|backup)\b", re.I)


# --------------------------------------------------------------------------
# parsing the records
# --------------------------------------------------------------------------
def parse_record(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    first, _, rest = text.partition("\n")
    title = re.sub(r"^#\s*[A-Z]+-\d+\s*-\s*", "", first).strip()
    fields = dict(re.findall(r"^\|\s*([^|]+?)\s*\|\s*(.*?)\s*\|\s*$", rest.split("\n## ")[0], flags=re.M))
    sections = {}
    for block in re.split(r"^## ", rest, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        sections[head.strip()] = body.strip()
    return {"title": title, "fields": fields, "sections": sections, "text": text}


def section(rec: dict, prefix: str) -> str:
    return next((v for k, v in rec["sections"].items() if k.startswith(prefix)), "")


def first_sentence(text: str) -> str:
    text = " ".join(text.split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


def client_quote(symptom: str) -> str:
    m = re.search(r'"([^"]+)"', symptom)
    return m.group(1).strip() if m else first_sentence(symptom)


def log_facts(incident: str) -> dict:
    out: dict = {}
    for build in ("faulted", "fixed"):
        path = next((d / f"api_drill-{incident}-{build}.jsonl" for d in LOG_DIRS
                     if (d / f"api_drill-{incident}-{build}.jsonl").exists()), None)
        if not path:
            continue
        recs = [r for r in monitoring.read_logs([path]) if r.get("route") != "/health"]
        errors = Counter((r["status"], r.get("error_code"), r["route"]) for r in recs if int(r["status"]) >= 400)
        routes: dict[str, list[float]] = {}
        for r in recs:
            routes.setdefault(r["route"], []).append(float(r.get("latency_ms") or 0))
        busiest = max(routes, key=lambda k: len(routes[k])) if routes else None
        out[build] = {"source": path.relative_to(config.ROOT).as_posix(), "requests": len(recs),
                      "errors": [{"status": s, "code": c, "route": rt, "count": n}
                                 for (s, c, rt), n in errors.most_common(3)],
                      "busiest_route": busiest,
                      "busiest_p95_ms": monitoring.percentile(routes[busiest], 95) if busiest else None,
                      "ddb_ops": sorted({str(r["ddb_op"]) for r in recs if r.get("ddb_op")})}
    return out


def sources(incident: str) -> dict:
    inc_path = DOCS / "incidents" / f"{incident}.md"
    if not inc_path.exists():
        raise FileNotFoundError(f"no incident record {inc_path}")
    inc = parse_record(inc_path)
    change_id = re.search(r"CHG-\d{3}", inc["fields"].get("Change", "")) or re.search(r"CHG-\d{3}", inc["text"])
    chg = parse_record(DOCS / "changes" / f"{change_id.group(0)}.md") if change_id else None
    return {"incident": incident, "inc": inc, "change_id": change_id.group(0) if change_id else None,
            "chg": chg, "logs": log_facts(incident)}


# --------------------------------------------------------------------------
# drafting
# --------------------------------------------------------------------------
def _top_error(src: dict) -> dict | None:
    errs = src["logs"].get("faulted", {}).get("errors", [])
    return errs[0] if errs else None


def draft_kb(src: dict) -> str:
    inc, chg, n = src["inc"], src["chg"], src["incident"][-3:]
    category = inc["fields"].get("Category", "")
    priority = inc["fields"].get("Priority", "").split(" ")[0]
    err = _top_error(src)
    faulted, fixed = src["logs"].get("faulted"), src["logs"].get("fixed")
    implemented = (chg["fields"].get("Implemented", "") if chg else "").split(",")[0]

    symptom = [client_quote(section(inc, "Symptom"))]
    if err:
        share = f"{err['count']} of {faulted['requests']} requests in the incident logs"
        symptom.append(f"Requests fail with HTTP {err['status']} and error code `{err['code']}` ({share}).")
    elif faulted and fixed and faulted["busiest_p95_ms"] and fixed["busiest_p95_ms"] \
            and faulted["busiest_p95_ms"] > 2 * fixed["busiest_p95_ms"]:
        symptom.append(f"95% of requests took up to {faulted['busiest_p95_ms']:.0f} ms during the incident, against "
                       f"{fixed['busiest_p95_ms']:.0f} ms normally.")

    code = f" (error code `{err['code']}`)" if err and err["code"] else ""
    cause = CAUSE.get(category, first_sentence(section(inc, "Root cause"))).format(code=code)
    if src["change_id"]:
        cause += f" It was fixed on our side by {src['change_id']}"
        cause += f" on {implemented}." if implemented else "."

    resolution = []
    if src["change_id"]:
        resolution.append(f"* Fixed permanently by {src['change_id']}. {AFTER_FIX.get(category, '')}".rstrip())
    else:
        resolution.append("* No action is needed on your side; we will confirm on your ticket when it is fixed.")
    workaround = re.sub(r"\s*\([^)]*\)", "", first_sentence(section(inc, "Workaround")))
    if workaround.lower().startswith("ask the client to "):
        resolution.append("* Temporary workaround if ever needed: " + workaround[len("Ask the client to "):])
    elif workaround and not INTERNAL.search(workaround) and not workaround.lower().startswith("none"):
        resolution.append(f"* Temporary workaround if ever needed: {workaround}")

    tier1 = ["Ask for the error code in the response body (or the `x-request-id` header) and the time it happened."]
    if err:
        tier1.append(f"Error code `{err['code']}` (HTTP {err['status']}) on `{err['route']}` matches "
                     f"{src['incident']}: send this article, then route to Tier 1.5 as **{priority}** with the "
                     f"request id (runbook {RUNBOOK.get(category, 'RB-cloudwatch-logs-triage')}).")
    elif faulted and faulted.get("busiest_route"):
        tier1.append(f"Slow or failing calls on `{faulted['busiest_route']}` match {src['incident']}: send this "
                     f"article, then route to Tier 1.5 as **{priority}** (runbook "
                     f"{RUNBOOK.get(category, 'RB-cloudwatch-logs-triage')}).")
    else:
        tier1.append(f"The symptom above matches {src['incident']}: send this article, then route to Tier 1.5 as "
                     f"**{priority}** (runbook {RUNBOOK.get(category, 'RB-cloudwatch-logs-triage')}).")
    if "Security" in category:
        tier1.append("Suspected data exposure: notify the Security / Privacy officer immediately (P1).")
    tier1.append("If the symptom does not match, check `/ui/known-issues` before raising a new ticket.")

    return "\n".join([
        f'# KB-{n} - "{re.sub(r"\s*\([^)]*\)", "", inc["title"])}"', "",
        f"**Applies to:** {APPLIES.get(category, 'MobilityTrack')}. **Related incident:** {src['incident']}.", "",
        f"_Draft generated by `python -m triage_lab kb generate {src['incident']}` from {src['incident']}, "
        f"{src['change_id'] or 'no change record'} and the request logs. Review before publishing._", "",
        "## Symptom", " ".join(symptom), "",
        "## Cause in plain language", cause, "",
        "## Resolution", *resolution, "",
        "## Tier 1: resolve or route at first contact", *[f"{i}. {s}" for i, s in enumerate(tier1, 1)], ""])


def draft_review(src: dict) -> str:
    inc, chg = src["inc"], src["chg"]
    f = inc["fields"]
    lines = [f"# PIR-{src['incident']} - Post-incident review: {inc['title']}", "",
             f"_Generated by `python -m triage_lab kb generate {src['incident']}` from the incident record, "
             f"{src['change_id'] or 'no change record'} and the request logs. Blameless format._", "",
             "| Field | Value |", "|---|---|"]
    for key in ("Priority", "Category", "Detected via", "Status", "Automated drill time"):
        if key in f:
            lines.append(f"| {key} | {f[key]} |")
    lines.append(f"| Change | {src['change_id'] or '-'} |")
    lines += ["", "## Summary", first_sentence(section(inc, "Root cause")), "",
              "## Customer impact", section(inc, "Impact"), "",
              "## Timeline", section(inc, "Status history") or "Not recorded.", "",
              "## Detection", f"Detected via {f.get('Detected via', 'not recorded')}."]
    faulted, fixed = src["logs"].get("faulted"), src["logs"].get("fixed")
    if faulted:
        lines += ["", "## Request-log evidence", "",
                  "| Build | Requests | Top errors | Busiest route | p95 (ms) | DynamoDB ops |",
                  "|---|---:|---|---|---:|---|"]
        for name, b in (("faulted", faulted), ("fixed", fixed)):
            if not b:
                continue
            errs = ", ".join(f"{e['count']}x {e['status']} {e['code']}" for e in b["errors"]) or "none"
            lines.append(f"| {name} | {b['requests']} | {errs} | `{b['busiest_route']}` | {b['busiest_p95_ms']} | "
                         f"{', '.join(b['ddb_ops']) or '-'} |")
        lines += ["", f"Source: `{faulted['source']}`" + (f", `{fixed['source']}`" if fixed else "") + "."]
    else:
        lines += ["", "## Request-log evidence", "No API request logs for this incident (batch/data path); evidence is "
                  f"in `evidence/{src['incident']}/`."]
    lines += ["", "## Root cause", section(inc, "Root cause"), "",
              "## Resolution", section(inc, "Permanent fix")]
    if chg:
        lines += ["", f"{src['change_id']}: " + " ".join(section(chg, "Description").split())]
    lines += ["", "## Validation", section(chg, "Validation") if chg else section(inc, "Validation"), "",
              "## What went well / what to improve", section(chg, "Post-implementation review") if chg else "-", "",
              "## Action items",
              f"- [ ] Publish the reviewed KB draft `docs/kb/drafts/KB-{src['incident'][-3:]}-draft.md`.",
              "- [ ] Confirm the matching alert rule in `monitoring/slo.yaml` would have fired for this symptom.",
              "- [ ] Link this review from the problem record if the symptom repeats (sla-policy: twice in 30 days).",
              ""]
    return "\n".join(lines)


def generate(incident: str, out_dir: Path | None = None, review_dir: Path | None = None,
             use_llm: bool = True) -> dict:
    from . import llm, llm_client, llm_tasks
    incident = incident.upper()
    src = sources(incident)
    kb = draft_kb(src)
    llm_result = {"ran": False, "reason": "disabled"}
    if use_llm and llm_client.enabled():          # Ollama or any OpenAI-compatible server (LLM_BASE_URL)
        res = llm_tasks.draft_kb(src)
        kb = res["text"]
        llm_result = {"ran": True, "accepted": res["path"] == "llm",
                      "reason": res.get("fallback_reason", "draft passed the guardrail"),
                      **{k: res[k] for k in ("path", "model", "prompt_version", "tokens")}}
    elif use_llm:
        llm_result = llm.rewrite_kb(kb, source_text=source_text(src))
        if llm_result.get("accepted"):
            kb = llm_result["text"]
    out_dir, review_dir = Path(out_dir or DRAFT_DIR), Path(review_dir or REVIEW_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    review_dir.mkdir(parents=True, exist_ok=True)
    kb_path = out_dir / f"KB-{incident[-3:]}-draft.md"
    kb_path.write_text(kb, encoding="utf-8", newline="\n")
    pir_path = review_dir / f"PIR-{incident}.md"
    pir_path.write_text(draft_review(src), encoding="utf-8", newline="\n")
    parsed = help_center.parse_kb(kb_path)
    return {"incident": incident, "kb_draft": kb_path, "review": pir_path, "parsed_sections": list(parsed["sections"]),
            "llm": {k: v for k, v in llm_result.items() if k != "text"}}


def source_text(src: dict) -> str:
    parts = [src["inc"]["text"], src["chg"]["text"] if src["chg"] else "", json.dumps(src["logs"])]
    return "\n".join(parts)


# --------------------------------------------------------------------------
# comparison with the hand-written articles
# --------------------------------------------------------------------------
def _norm_heading(h: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", h).strip().lower()


def _all_sections(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    out = {}
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        out[_norm_heading(head)] = body.strip()
    return out


KEY_FACT = re.compile(r"\b(?:[A-Z]+-\d{3}|[A-Z]{2,}(?:_[A-Z]+)+|[1-5]\d\d)\b")


def compare(incident: str, draft_path: Path) -> dict:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    n = incident[-1]
    hand_path = next((DOCS / "kb").glob(f"KB-00{n}-*.md"))
    hand, draft = _all_sections(hand_path), _all_sections(draft_path)
    covered = [h for h in hand if h in draft]
    sims = {}
    for h in covered:
        vec = TfidfVectorizer(stop_words="english").fit([hand[h], draft[h]])
        m = vec.transform([hand[h], draft[h]])
        sims[h] = round(float(cosine_similarity(m[0], m[1])[0][0]), 3)
    hand_facts = set(KEY_FACT.findall(hand_path.read_text(encoding="utf-8")))
    draft_facts = set(KEY_FACT.findall(draft_path.read_text(encoding="utf-8")))
    return {"incident": incident, "hand_written": hand_path.name, "sections_hand": len(hand),
            "sections_covered": len(covered), "section_coverage": round(len(covered) / len(hand), 4),
            "section_similarity": sims,
            "mean_similarity": round(sum(sims.values()) / len(sims), 3) if sims else 0.0,
            "key_facts_hand": sorted(hand_facts), "key_facts_in_draft": sorted(hand_facts & draft_facts),
            "key_fact_coverage": round(len(hand_facts & draft_facts) / len(hand_facts), 4) if hand_facts else None}
