"""Top-k retrieval of similar past tickets and KB articles for the LLM context (TF-IDF + cosine).

Past tickets are the 150 v2 feedback tickets (de-duplicated) with their confirmed category, i.e. the
history a support desk would have. The evaluation sets in eval/datasets are never indexed.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import feedback, help_center


@dataclass(frozen=True)
class Hit:
    kind: str       # "ticket" or "kb"
    ref: str
    text: str
    label: str
    score: float


@lru_cache(maxsize=1)
def _index():
    df, latent = feedback.generate()
    docs, seen = [], set()
    for ticket_id, text, label in zip(df.ticket_id, df.text, latent, strict=True):
        base = next((t for t in feedback.THEMES[label][4] if text.startswith(t)), text)
        if base not in seen:
            seen.add(base)
            docs.append(("ticket", ticket_id, base, label))
    for a in help_center.articles():
        body = " ".join(a["sections"].get("Symptom", "").split())
        docs.append(("kb", a["id"], f"{a['title']}. {body}", a["related"].split(" ")[0]))
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
    matrix = vec.fit_transform([feedback.clean(d[2]) for d in docs])
    return docs, vec, matrix


def top_k(text: str, k_tickets: int = 3, k_kb: int = 1) -> list[Hit]:
    """Best matches first; anything with zero similarity is left out."""
    docs, vec, matrix = _index()
    sims = cosine_similarity(vec.transform([feedback.clean(text)]), matrix)[0]
    want, hits = {"ticket": k_tickets, "kb": k_kb}, []
    for i in sims.argsort()[::-1]:
        kind, ref, body, label = docs[int(i)]
        if sims[i] <= 0:
            break
        if want[kind] > 0:
            want[kind] -= 1
            hits.append(Hit(kind, ref, body, label, round(float(sims[i]), 4)))
    return hits
