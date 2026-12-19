"""User feedback synthesis for MobilityTrack (fictional): synthetic tickets -> themes -> incidents.

generate()  writes data/feedback/user_feedback.csv: ~150 user-reported tickets and comments from the
            three client firms. The latent theme used to write each row is NOT stored in the CSV.
analyze()   cleans text, clusters it with TF-IDF + KMeans, names each cluster from its top terms,
            measures size, severity mix, example quotes and weekly trend, and links every theme to the
            incidents (INC-001..006) whose incident record + KB article are most similar (cosine
            similarity in the same TF-IDF space).
main()      writes docs/product/feedback_themes.md and docs/product/feedback_themes.json.

Usage: python -m triage_lab.feedback
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "data" / "feedback" / "user_feedback.csv"
DOCS = ROOT / "docs"
OUT_MD = DOCS / "product" / "feedback_themes.md"
OUT_JSON = DOCS / "product" / "feedback_themes.json"
SEED = 7
N_ITEMS = 150
N_CLUSTERS = 12           # over-segment (1.5x the ~8 expected themes), then merge clusters that get the same name
DOMAIN_STOP_WORDS = ["travel", "employee", "employees", "record", "records", "please", "mobilitytrack", "today", "team",
                     "advise", "ticket", "raised", "admin", "happened", "blocking", "confirm", "fix"]
LINK_THRESHOLD = 0.15      # minimum cosine similarity to call a theme related to an incident
STRONG_LINK = 0.45         # similarity above which a non-spiking theme counts as an early warning for that incident
INCIDENT_DRIVEN_SHARE = 0.5  # a theme is incident-driven when at least half its tickets fall in the incident week
INCIDENT_DATE = "2026-12-10"
FIRMS = ["Aldervale Consulting", "Brightmoor Engineering", "Cedarpoint Analytics"]
INCIDENTS = ["INC-001", "INC-002", "INC-003", "INC-004", "INC-005", "INC-006"]

# latent theme -> (product area, weight, severity mix [Critical, High, Medium, Low], incident-week share, templates)
THEMES = {
    "auth": ("API / integration", 0.12, (0.05, 0.60, 0.30, 0.05), 0.70, [
        "Our HR integration gets 401 Unauthorized even though the token was just issued.",
        "Integration calls fail with AUTH_INVALID_SCHEME, the bearer token works in Postman.",
        "Since this morning every API call from our HR system returns 401 with a valid token.",
        "401 unauthorized on all integration requests; we send the header as bearer lowercase.",
        "Token is valid but the API says unauthorized 401 for our nightly HR sync.",
    ]),
    "dates": ("Partner feed", 0.12, (0.05, 0.55, 0.35, 0.05), 0.70, [
        "Partner feed travel records are rejected with 422, dates are in DD-MM-YYYY format.",
        "Our booking partner sends dates like 15-12-2026 and the API rejects them with VALIDATION_DATE_FORMAT.",
        "Feed upload failed: 422 date format error on start_date for every partner record.",
        "Travel records from the partner feed bounce with a date format validation error.",
        "Why does the date 03-11-2026 fail validation? The partner feed always used day-month-year.",
    ]),
    "dupes": ("Data / 183-day", 0.13, (0.35, 0.45, 0.15, 0.05), 0.60, [
        "An employee is flagged over 183 days in a country but HR says they were there much less.",
        "Trips appear twice after the file was delivered again, so days in country are doubled.",
        "Duplicate travel records after the SFTP re-delivery created a false 183-day flag.",
        "We see the same trip listed twice and the 183 day flag is now wrong for several employees.",
        "Days counted twice for our staff after yesterday's file, tax team is worried about the 183-day rule.",
    ]),
    "submit": ("Web UI", 0.11, (0.0, 0.25, 0.60, 0.15), 0.75, [
        "Clicking Submit on the travel form does nothing and the record is not saved.",
        "The submit button on the web page is dead, no message appears when I click it.",
        "Travel form will not submit; Get token works but Submit travel record does nothing.",
        "Nothing happens when I press submit travel record in the browser.",
    ]),
    "exposure": ("Reports / security", 0.08, (0.70, 0.30, 0.0, 0.0), 0.80, [
        "Our days-in-country report shows employees that are not ours, from another firm.",
        "Report contains people from a different company, this is a data exposure.",
        "Security concern: the report lists another firm's employees and their travel.",
        "We can see other clients' employee travel in our report export.",
    ]),
    "slow": ("Performance", 0.13, (0.0, 0.25, 0.55, 0.20), 0.35, [
        "Employee travel history takes several seconds to load.",
        "Travel history page is very slow, sometimes 6 seconds per employee.",
        "Looking up an employee's travel is slow and our integration times out.",
        "Performance is getting worse, travel history loads slowly every morning.",
        "Slow response when opening the travel history for any employee.",
    ]),
    "howto": ("Help / how-to", 0.17, (0.0, 0.05, 0.35, 0.60), 0.15, [
        "How do I get an access token for the web page, which client ID should I use?",
        "What does the 183-day flag mean and how is it calculated?",
        "Is there documentation explaining each field on the travel form?",
        "Which date format should we use for start date and end date?",
        "Where can I find help articles or known issues before raising a ticket?",
        "What does the purpose field mean, and is it required?",
        "How do I know if a problem is already known and has a workaround?",
    ]),
    "feature": ("Feature request", 0.14, (0.0, 0.0, 0.40, 0.60), 0.10, [
        "Please add an alert before an employee reaches 183 days in a country.",
        "Feature request: export the days per country table to Excel.",
        "Can we upload travel records in bulk from a spreadsheet in the web page?",
        "We need a year selector, the table only shows the current year.",
        "Would like email notifications when someone gets close to the 183 day threshold.",
        "Please allow filtering the report by department.",
    ]),
}
LABELS = {  # keyword rules that name a cluster from its top terms (whole-word match)
    "Integration 401 / token rejected": ["401", "unauthorized", "bearer", "auth", "integration"],
    "Partner date format rejected (422)": ["422", "format", "partner", "dd", "feed", "validation"],
    "Duplicate trips and false 183-day flags": ["duplicate", "twice", "doubled", "flagged", "delivered", "delivery"],
    "Submit button does nothing": ["submit", "button", "click", "press", "dead"],
    "Other firms' data in reports": ["firm", "exposure", "company", "clients", "security"],
    "Slow travel history": ["slow", "slowly", "seconds", "loads", "performance", "times"],
    "How-to and field help questions": ["mean", "documentation", "help", "known", "field", "purpose", "required", "calculated", "articles", "use"],
    "Feature requests (alerts, export, year)": ["add", "export", "bulk", "selector", "notifications", "alert", "request", "filtering", "excel"],
}


def generate(seed: int = SEED, n: int = N_ITEMS) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(seed)
    keys = list(THEMES)
    w = np.array([THEMES[k][1] for k in keys])
    start, end = pd.Timestamp("2026-09-01"), pd.Timestamp("2026-12-18")
    inc_week = pd.Timestamp(INCIDENT_DATE) - pd.Timedelta(days=3)
    rows, latent = [], []
    for i in range(n):
        k = keys[rng.choice(len(keys), p=w / w.sum())]
        area, _, sev, inc_share, templates = THEMES[k]
        if rng.random() < inc_share:   # incident-driven tickets cluster in the week around the incident
            d = inc_week + pd.Timedelta(days=int(rng.integers(0, 8)))
        else:
            d = start + pd.Timedelta(days=int(rng.integers(0, (end - start).days + 1)))
        text = str(rng.choice(templates))
        if rng.random() < 0.3:
            text += " " + rng.choice(["Please advise.", "This is blocking our team.", "Ticket raised by our HR admin.",
                                      "Happened again today.", "Can you confirm a fix date?"])
        rows.append({"ticket_id": f"FB-{i + 1:04d}", "date": d.strftime("%Y-%m-%d"),
                     "firm": FIRMS[int(rng.integers(0, 3))],
                     "channel": str(rng.choice(["Support ticket", "In-app comment", "Account manager"], p=[0.6, 0.25, 0.15])),
                     "product_area": area,
                     "severity": str(rng.choice(["Critical", "High", "Medium", "Low"], p=sev)), "text": text})
        latent.append(k)
    df = pd.DataFrame(rows)
    order = df.sort_values(["date", "ticket_id"]).index
    return df.loc[order].reset_index(drop=True), pd.Series(latent).loc[order].reset_index(drop=True)


def clean(text: str) -> str:
    t = text.lower()
    t = re.sub(r"\b\d{1,2}-\d{1,2}-\d{4}\b", " dd mm yyyy ", t)     # concrete dates -> token
    t = re.sub(r"\b(fb|inc|kb|chg)-\d+\b", " ", t)                    # ticket/record ids
    t = t.replace("_", " ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def incident_corpus() -> dict[str, str]:
    out = {}
    for inc in INCIDENTS:
        n = inc[-1]
        txt = (DOCS / "incidents" / f"{inc}.md").read_text(encoding="utf-8")
        kb = next((DOCS / "kb").glob(f"KB-00{n}-*.md")).read_text(encoding="utf-8")
        out[inc] = clean(txt + " " + kb)
    return out


def label(terms: list[str]) -> str:
    scores = {lab: sum(len(terms) - i for i, t in enumerate(terms) for kw in kws if kw in t.split()) for lab, kws in LABELS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "Other: " + ", ".join(terms[:3])


def purity(assigned, latent) -> float:
    ct = pd.crosstab(pd.Series(assigned).values, pd.Series(latent).values)
    return float(ct.max(axis=1).sum() / ct.values.sum())


def analyze(df: pd.DataFrame, k: int = N_CLUSTERS, latent: pd.Series | None = None) -> dict:
    texts = df.text.map(clean)
    vec = TfidfVectorizer(stop_words=list(ENGLISH_STOP_WORDS.union(DOMAIN_STOP_WORDS)), ngram_range=(1, 2), min_df=2,
                          sublinear_tf=True)
    X = vec.fit_transform(texts).toarray()
    km = KMeans(n_clusters=k, n_init=20, random_state=SEED).fit(X)
    terms = np.array(vec.get_feature_names_out())
    cluster_name = {c: label(list(terms[np.argsort(km.cluster_centers_[c])[::-1][:10]])) for c in range(k)}
    corpus = incident_corpus()
    inc_vecs = vec.transform(list(corpus.values()))
    df = df.copy()
    df["theme"] = [cluster_name[c] for c in km.labels_]
    df["week"] = pd.to_datetime(df.date).dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
    weeks = sorted(df.week.unique())
    themes = []
    for name, g in sorted(df.groupby("theme"), key=lambda x: -len(x[1])):
        idx = g.index.to_numpy()
        centre = X[idx].mean(axis=0)
        sim = cosine_similarity(centre.reshape(1, -1), inc_vecs)[0]
        dist = ((X[idx] - centre) ** 2).sum(axis=1)
        quotes = g.assign(d=dist).sort_values("d").drop_duplicates("text").text.head(3).tolist()
        links = [{"incident": inc, "similarity": round(float(v), 3)}
                 for inc, v in sorted(zip(corpus, sim), key=lambda x: -x[1]) if v >= LINK_THRESHOLD][:2]
        weekly = g.week.value_counts().reindex(weeks, fill_value=0)
        in_week = int(((g.date >= "2026-12-07") & (g.date <= "2026-12-14")).sum())
        agree = None
        if latent is not None:
            lat = latent.loc[idx]
            agree = round(float((lat == lat.mode().iloc[0]).mean()), 4)
        themes.append({
            "theme": name, "clusters_merged": int(sum(1 for v in cluster_name.values() if v == name)),
            "tickets": int(len(g)), "share": round(len(g) / len(df), 4),
            "top_terms": [str(t) for t in terms[np.argsort(centre)[::-1][:6]]],
            "severity": g.severity.value_counts().reindex(["Critical", "High", "Medium", "Low"], fill_value=0).astype(int).to_dict(),
            "firms": int(g.firm.nunique()),
            "before_incident_week": int((g.date < "2026-12-07").sum()),
            "incident_week": int(((g.date >= "2026-12-07") & (g.date <= "2026-12-14")).sum()),
            "after_incident_week": int((g.date > "2026-12-14").sum()),
            "peak_week": str(weekly.idxmax()), "peak_week_tickets": int(weekly.max()),
            "weekly": {w: int(v) for w, v in weekly.items()},
            "incident_week_share": round(in_week / len(g), 4),
            "incident_driven": bool(in_week / len(g) >= INCIDENT_DRIVEN_SHARE),
            "matches_latent": agree,
            "related_incidents": links, "quotes": quotes,
        })
    return {"tickets": int(len(df)), "date_min": df.date.min(), "date_max": df.date.max(),
            "firms": df.firm.value_counts().to_dict(), "channels": df.channel.value_counts().to_dict(),
            "severity": df.severity.value_counts().to_dict(), "k": k, "link_threshold": LINK_THRESHOLD,
            "themes": themes, "assignments": dict(zip(df.ticket_id, df.theme))}


def write_markdown(res: dict) -> str:
    th = res["themes"]
    L = ["# User feedback themes", "",
         f"Source: `data/feedback/user_feedback.csv`: {res['tickets']} synthetic user-reported tickets and comments from "
         f"{len(res['firms'])} fictional client firms, {res['date_min']} to {res['date_max']} "
         f"({', '.join(f'{k}: {v}' for k, v in res['channels'].items())}). Generated by `python -m triage_lab.feedback`.", "",
         "## Method", "",
         "1. Clean text: lower case; concrete dates become `dd mm yyyy`; ticket and record ids and punctuation are removed.",
         f"2. TF-IDF (unigrams + bigrams, English plus domain stop words such as 'travel' and 'employee', min_df=2), then KMeans "
         f"with k={res['k']} (fixed seed, 20 restarts). k is set at about 1.5x the expected number of themes on purpose.",
         f"3. Each cluster is named from its top terms with a keyword rule table (`LABELS` in `triage_lab/feedback.py`); clusters with "
         f"the same name are merged, giving {len(res['themes'])} themes.",
         f"4. Linking to incidents: each incident record plus its KB article is projected into the same TF-IDF space; a theme is "
         f"linked to an incident when the cosine similarity between the cluster centre and that document is at least {res['link_threshold']}.",
         f"5. Validation: {res['purity']:.1%} of tickets fall in the cluster that matches the latent theme used by the synthetic "
         "generator (purity; the latent theme is not in the CSV).", "",
         "## Themes", "",
         "| # | Theme | Tickets | Share | Critical/High | Firms | Before 7 Dec | 7-14 Dec | After 14 Dec | Incident-driven | Related incidents (similarity) | Validation |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|---:|"]
    for i, t in enumerate(th, 1):
        ch = t["severity"]["Critical"] + t["severity"]["High"]
        links = ", ".join(f"{l['incident']} ({l['similarity']:.2f})" for l in t["related_incidents"]) or "none (no incident above threshold)"
        L.append(f"| {i} | {t['theme']} | {t['tickets']} | {t['share']:.0%} | {ch} | {t['firms']} | {t['before_incident_week']} | "
                 f"{t['incident_week']} | {t['after_incident_week']} | {'yes' if t['incident_driven'] else 'no'} ({t['incident_week_share']:.0%}) | "
                 f"{links} | {t['matches_latent']:.0%} |")
    L += ["", "Incidents were drilled on 2026-12-10, so 7-14 Dec is the incident week. **Incident-driven** = at least "
          f"{INCIDENT_DRIVEN_SHARE:.0%} of the theme's tickets arrived in that week. **Related incidents** = textual similarity "
          "(topic overlap), not cause: a theme can be about the same subject as an incident without being caused by it. "
          "**Validation** = share of the theme's tickets whose hidden generator label equals the theme's majority label.", "",
          "Known limitation: short how-to questions share words with the incident themes they ask about (for example 'form' and "
          "'does' with the Submit theme, '183 days' with feature requests), so some of them are grouped there. A dedicated how-to "
          "theme is still found; the validation column shows how mixed each theme is.", "", "## Trend over time (tickets per week)", "",
          "| Week starting | " + " | ".join(f"T{i}" for i in range(1, len(th) + 1)) + " | Total |",
          "|---|" + "---:|" * (len(th) + 1)]
    weeks = list(th[0]["weekly"])
    for w in weeks:
        vals = [t["weekly"][w] for t in th]
        L.append(f"| {w} | " + " | ".join(str(v) for v in vals) + f" | {sum(vals)} |")
    L += ["", "T1..T%d follow the theme numbers above." % len(th), "", "## Example quotes", ""]
    for i, t in enumerate(th, 1):
        L += [f"**T{i} {t['theme']}** ({t['tickets']} tickets; top terms: {', '.join(t['top_terms'][:5])})", ""]
        L += [f"> {q}" for q in t["quotes"]] + [""]
    drv = [t for t in th if t["incident_driven"]]
    early = [t for t in th if not t["incident_driven"] and t["related_incidents"] and t["related_incidents"][0]["similarity"] >= STRONG_LINK]
    other = [t for t in th if not t["incident_driven"] and t not in early]
    L += ["## So what", "",
          f"- **Incident-driven ({len(drv)} themes, {sum(t['tickets'] for t in drv)} tickets)**, each with a clear match to one incident: "
          + "; ".join(f"{t['theme']} -> {t['related_incidents'][0]['incident'] if t['related_incidents'] else 'none'}" for t in drv)
          + ". Their volume peaks in the incident week, so a known-issues page with workarounds would deflect repeat tickets while a fix is in progress."]
    for t in early:
        L.append(f"- **Early warning:** {t['theme']} ({t['tickets']} tickets) matches {t['related_incidents'][0]['incident']} "
                 f"(similarity {t['related_incidents'][0]['similarity']:.2f}) but {t['before_incident_week']} tickets arrived before the "
                 "incident week. User complaints were a leading indicator; trending this theme weekly would have raised it earlier.")
    L += [f"- **Steady demand ({len(other)} themes, {sum(t['tickets'] for t in other)} tickets), not incident spikes:** "
          + "; ".join(f"{t['theme']} ({t['tickets']})" for t in other)
          + ". These are product gaps: in-app help and self-service for the how-to questions, and backlog items for the feature requests.",
          "- User stories and RICE scores built from these themes: `user_stories.md`.", ""]
    return "\n".join(L)


def main() -> dict:
    CSV.parent.mkdir(parents=True, exist_ok=True)
    df, latent = generate()
    df.to_csv(CSV, index=False, lineterminator="\n")
    res = analyze(df, latent=latent)
    res["purity"] = round(purity([res["assignments"][t] for t in df.ticket_id], latent), 4)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(write_markdown(res), encoding="utf-8", newline="\n")
    out = {k: v for k, v in res.items() if k != "assignments"}
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    for t in res["themes"]:
        print(f"{t['tickets']:4d} {t['theme']:45s} {t['related_incidents']} {t['top_terms'][:4]}")
    print("purity", res["purity"])
    return res


if __name__ == "__main__":
    main()
