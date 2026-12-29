"""Automatic first-line triage of a ticket from its text only.

The customer's product_area and severity fields are not used for classification: they are what a
human picked, and the synthetic generator writes product_area 1:1 from the hidden label, so using it
would make the accuracy figure meaningless.

1. Security words (another firm's data, exposure) -> P1 data exposure (sla-policy: security starts at P1).
2. A question without a failure signal -> how-to; a request without a failure signal -> feature request.
3. Otherwise the ticket is matched to the closest incident record + KB article with the same TF-IDF
   setup as triage_lab/feedback.py (cleaning, stop words, 1-2 grams) and cosine similarity;
   the incident's category gives priority, owner team and the KB article for the first response.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .. import feedback, help_center

# Single short tickets give sparser vectors than the theme centroids feedback.py links with 0.15,
# so a ticket is matched to an incident at a lower floor (set on this dataset; see REPORT_v2.md).
MATCH_THRESHOLD = 0.05
ESCALATE = ("P1", "P2")     # docs/sla-policy.md: these need an engineer straight away

# category -> (product area, priority, owner team, incident)
CATEGORIES = {
    "auth": ("API / integration", "P2", "Tier 1.5 application support -> Tier 2 API team", "INC-001"),
    "dates": ("Partner feed", "P2", "Tier 1.5 application support -> Tier 2 integrations team", "INC-002"),
    "dupes": ("Data / 183-day", "P1", "Tier 1.5 application support -> Tier 2 data team", "INC-003"),
    "submit": ("Web UI", "P3", "Tier 1.5 application support -> Tier 2 web UI team", "INC-004"),
    "exposure": ("Reports / security", "P1", "Security / Privacy officer + Tier 2 API team", "INC-005"),
    "slow": ("Performance", "P3", "Tier 1.5 application support -> Tier 2 API team", "INC-006"),
    "howto": ("Help / how-to", "P4", "Tier 1 service desk", None),
    "feature": ("Feature request", "P4", "Product owner (backlog)", None),
    "other": ("Unclassified", "P3", "Tier 1.5 application support", None),
}
INCIDENT_CATEGORY = {inc: cat for cat, (_, _, _, inc) in CATEGORIES.items() if inc}

SECURITY = re.compile(r"\b((another|other|different) (firm|company)|other clients?'?|data exposure|"
                      r"security (concern|issue|incident)|not ours|someone else's)\b", re.I)
FAILURE = re.compile(r"\b([45]\d\d|fail(s|ed|ing)?|error|reject(ed|s)?|bounce|slow(ly)?|times? out|does nothing|"
                     r"nothing happens|dead|not saved|twice|doubled|duplicate|wrong|unauthori[sz]ed|denied|"
                     r"won'?t|will not|cannot|can't)\b", re.I)
QUESTION = re.compile(r"^\s*(how|what|which|where|when|why|who|is there|are there|do i|do we|can i|should)\b", re.I)
FEATURE = re.compile(r"\b(feature request|please (add|allow|support)|would (like|love)|we need (a|an|to)|"
                     r"can we (get|have|upload|export)|could you add|it would be (nice|great)|wish)\b", re.I)


@dataclass
class Triage:
    category: str
    product_area: str
    priority: str
    owner_team: str
    incident: str | None
    kb_id: str | None
    kb_score: float
    rule: str
    escalate: bool = False
    path: str = "rules"


@lru_cache(maxsize=1)
def _model():
    corpus = feedback.incident_corpus()
    df, _ = feedback.generate()
    vec = TfidfVectorizer(stop_words=list(ENGLISH_STOP_WORDS.union(feedback.DOMAIN_STOP_WORDS)),
                          ngram_range=(1, 2), min_df=2, sublinear_tf=True)
    vec.fit(list(df.text.map(feedback.clean)) + list(corpus.values()))
    return vec, list(corpus), vec.transform(list(corpus.values()))


def kb_for_incident(incident: str) -> dict | None:
    for a in help_center.articles():
        if incident in a["related"]:
            return a
    return None


def match_incident(text: str) -> tuple[str, float]:
    vec, incidents, inc_matrix = _model()
    sims = cosine_similarity(vec.transform([feedback.clean(text)]), inc_matrix)[0]
    best = int(sims.argmax())
    return incidents[best], float(sims[best])


def classify(text: str) -> Triage:
    incident, score = match_incident(text)
    failure = bool(FAILURE.search(text))
    if SECURITY.search(text):
        cat, rule = "exposure", "security keywords -> P1 (sla-policy: security starts at P1)"
    elif QUESTION.search(text) and not failure:
        cat, rule = "howto", "question without a failure signal"
    elif FEATURE.search(text) and not failure:
        cat, rule = "feature", "request without a failure signal"
    elif score >= MATCH_THRESHOLD:
        cat, rule = INCIDENT_CATEGORY[incident], f"TF-IDF match {incident} (cosine {score:.2f})"
    else:
        cat, rule = "other", f"no incident above {MATCH_THRESHOLD} (best {incident} {score:.2f})"
    area, prio, owner, cat_incident = CATEGORIES[cat]
    kb = kb_for_incident(cat_incident) if cat_incident else None
    return Triage(category=cat, product_area=area, priority=prio, owner_team=owner, incident=cat_incident,
                  kb_id=kb["id"] if kb else None, kb_score=round(score, 4), rule=rule,
                  escalate=prio in ESCALATE)


def classify_llm(text: str) -> Triage:
    """LLM triage (rules on failure). Owner team, incident and KB article follow from the category."""
    from .. import llm_tasks
    r = llm_tasks.triage_ticket(text)
    if r["path"] != "llm":
        t = classify(text)
        t.path, t.rule = "fallback", f"{t.rule} [LLM not used: {r['fallback_reason']}]"
        return t
    area, _, owner, incident = CATEGORIES[r["category"]]
    kb = kb_for_incident(incident) if incident else None
    flag = " [possible prompt injection, check by hand]" if r["injection_suspected"] else ""
    return Triage(category=r["category"], product_area=area, priority=r["priority"], owner_team=owner,
                  incident=incident, kb_id=kb["id"] if kb else None, kb_score=0.0,
                  rule=f"{r['model']} prompt {r['prompt_version']}: {r['reason']}{flag}",
                  escalate=r["escalate"], path="llm")


def _plain(md: str) -> str:
    return re.sub(r"`([^`]*)`", r"\1", md).replace("**", "").strip()


def first_response(t: Triage, firm: str, cadence: str) -> str:
    """Suggested first reply, built only from the KB article's customer-facing sections."""
    greeting = f"Hello {firm} team,\n\nThank you for contacting MobilityTrack support."
    if t.kb_id:
        kb = help_center.article(t.kb_id)
        s = kb["sections"]
        body = (f"{greeting} Your report matches a known issue: {kb['title']} ({kb['id']}).\n\n"
                f"What you may see:\n{_plain(s.get('Symptom', ''))}\n\n"
                f"Why it happens:\n{_plain(s.get('Cause in plain language', ''))}\n\n"
                f"What to do now:\n{_plain(s.get('Resolution', ''))}\n\n"
                f"Help Center article: /ui/help/{kb['id']}\n"
                f"This ticket is priority {t.priority}; we will update you {cadence}.")
        return body
    if t.category == "howto":
        return (f"{greeting} Answers to common questions, field-by-field help and the known-issues list are in "
                "the Help Center (/ui/help and /ui/known-issues). If that does not answer your question, reply "
                f"here and a support analyst will follow up. This ticket is priority {t.priority}.")
    if t.category == "feature":
        return (f"{greeting} We have logged your suggestion for the product team's backlog review. We will update "
                f"this ticket when it has been reviewed. This ticket is priority {t.priority}.")
    return (f"{greeting} We have received your report and a support analyst is reviewing it. Please reply with "
            "the time of the problem and, if shown, the request id or error code. "
            f"This ticket is priority {t.priority}; we will update you {cadence}.")
