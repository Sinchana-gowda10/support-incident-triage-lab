"""User stories with Given/When/Then criteria and RICE scores, built from docs/product/feedback_themes.json.

RICE = Reach x Impact x Confidence / Effort
  Reach      tickets in the related feedback theme(s), Sep-Dec 2026 (see `reach_source` for each story)
  Impact     0.25 minimal, 0.5 low, 1 medium, 2 high, 3 massive
  Confidence 0.5 / 0.8 / 1.0
  Effort     person-weeks
Priority: P1 if RICE >= 30, P2 if RICE >= 15, otherwise P3.

Usage: python -m triage_lab.backlog  -> docs/product/user_stories.md and docs/product/backlog.json
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEMES_JSON = ROOT / "docs" / "product" / "feedback_themes.json"
OUT_MD = ROOT / "docs" / "product" / "user_stories.md"
OUT_JSON = ROOT / "docs" / "product" / "backlog.json"


def _themes() -> dict:
    return {t["theme"]: t for t in json.loads(THEMES_JSON.read_text(encoding="utf-8"))["themes"]}


def stories() -> list[dict]:
    th = _themes()
    n = lambda name: th[name]["tickets"]
    kb_themes = [t for t in th.values() if t["related_incidents"] and t["related_incidents"][0]["similarity"] >= 0.45]
    kb_reach = sum(t["tickets"] for t in kb_themes)
    linked_incident_week = sum(t["incident_week"] for t in kb_themes)
    S = [
        dict(id="US-01", incident="INC-001", theme="Integration 401 / token rejected",
             title="Integration tokens accepted regardless of scheme case",
             story="As an HR integration engineer at a client firm, I want the API to accept the Bearer scheme in any letter case "
                   "and return a specific error code when authentication fails, so that our nightly sync does not break on header formatting.",
             ac=["Given a valid token sent as `Authorization: bearer <token>`, when the integration calls the API, then the call succeeds (not 401).",
                 "Given an expired token, when any endpoint is called, then the response is 401 with error code `AUTH_EXPIRED`.",
                 "Given a missing or malformed header, when any endpoint is called, then the response is 401 with a specific error code, never a generic failure."],
             reach=n("Integration 401 / token rejected"), reach_source="tickets in theme 'Integration 401 / token rejected'",
             impact=2, conf=1.0, effort=0.5, status="Done (CHG-001, v1.0.0)"),
        dict(id="US-02", incident="INC-002", theme="Partner date format rejected (422)",
             title="Partner feed dates in DD-MM-YYYY accepted",
             story="As a booking partner sending travel records, I want dates in DD-MM-YYYY to be accepted and stored as ISO 8601, "
                   "so that our feed is not rejected after a format change on your side.",
             ac=["Given a record with start_date `15-12-2026`, when it is posted, then it is saved with `2026-12-15` (201).",
                 "Given an impossible date such as `2026-13-45`, when it is posted, then the response is 422 `VALIDATION_DATE_FORMAT`.",
                 "Given end_date before start_date, when the record is posted, then the response is 422."],
             reach=n("Partner date format rejected (422)"), reach_source="tickets in theme 'Partner date format rejected (422)'",
             impact=2, conf=1.0, effort=1, status="Done (CHG-002, v1.0.0)"),
        dict(id="US-03", incident="INC-003", theme="Duplicate trips and false 183-day flags",
             title="Re-delivered files never create duplicate trips",
             story="As a client HR administrator, I want a re-delivered travel file to be skipped and duplicate trips never counted twice, "
                   "so that employees are not falsely flagged over 183 days in a country.",
             ac=["Given a file that was already loaded, when it is delivered again, then it is skipped as a duplicate and no rows are added.",
                 "Given the same rows in a renamed file, when it is loaded, then no duplicate trips are created.",
                 "Given duplicates already in the database, when the safe fix runs, then they are removed with a backup and the 183-day flags are recalculated."],
             reach=n("Duplicate trips and false 183-day flags"), reach_source="tickets in theme 'Duplicate trips and false 183-day flags'",
             impact=3, conf=1.0, effort=2, status="Done (CHG-003, v1.0.0)"),
        dict(id="US-04", incident="INC-004", theme="Submit button does nothing",
             title="Travel form Submit always saves or explains the error",
             story="As a client HR user, I want the Submit button on the travel form to save the record or show a clear error, "
                   "so that I never lose an entry silently.",
             ac=["Given a signed-in user and a valid form, when they click Submit travel record, then a POST /travel is sent and 'Saved TR-...' is shown.",
                 "Given an invalid record, when they click Submit, then the error code and message are shown on the page.",
                 "Given a release, when the UI is built, then every element id the script uses exists in the page (regression check)."],
             reach=n("Submit button does nothing"), reach_source="tickets in theme 'Submit button does nothing' (includes some form how-to questions)",
             impact=1, conf=0.8, effort=0.5, status="Done (CHG-004, v1.0.0)"),
        dict(id="US-05", incident="INC-005", theme="Other firms' data in reports",
             title="Reports only ever contain my firm's employees",
             story="As a client firm administrator, I want the days-in-country report to contain only my firm's employees, "
                   "so that our data is never exposed to, or mixed with, another firm's.",
             ac=["Given an ALD admin token, when the report is requested with `?firm=BRM`, then the response is 403.",
                 "Given any admin token, when the report is requested, then every row belongs to the caller's firm.",
                 "Given a viewer-role token, when the report is requested, then the response is 403."],
             reach=n("Other firms' data in reports"), reach_source="tickets in theme 'Other firms' data in reports'",
             impact=3, conf=1.0, effort=1, status="Done (CHG-005, v1.0.0)"),
        dict(id="US-06", incident="INC-006", theme="Slow travel history",
             title="Travel history loads in under a second",
             story="As a client HR user, I want an employee's travel history to load quickly whatever the size of the database, "
                   "so that lookups and integrations do not time out.",
             ac=["Given an employee lookup, when the API reads travel records, then it uses a tenant-scoped GSI Query, never a table Scan.",
                 "Given the request log, when a lookup completes, then it records the DynamoDB operation and items read."],
             reach=n("Slow travel history"), reach_source="tickets in theme 'Slow travel history'",
             impact=1, conf=1.0, effort=1, status="Done (CHG-006, v1.0.0)"),
        dict(id="US-07", incident=None, theme="How-to and field help questions",
             title="'?' help on every field and action",
             story="As a new client HR user, I want a '?' next to every field and button that explains it in plain language, "
                   "so that I can complete the travel form without raising a ticket.",
             ac=["Given the /ui page, when I look at any input, select or button, then it has a '?' help icon.",
                 "Given a '?' icon, when I hover over it or focus it with the keyboard, then a tooltip explains the field; Escape hides it.",
                 "Given the tooltips are added, when the page loads, then the existing sign-in, submit and lookup flows still work."],
             reach=n("How-to and field help questions"), reach_source="tickets in theme 'How-to and field help questions'",
             impact=0.5, conf=0.8, effort=0.5, status="Done (v1.1.0)"),
        dict(id="US-08", incident=None, theme="(all incident-linked themes)",
             title="Help Center built from KB articles",
             story="As a client user with a problem, I want to read how-to articles inside the app, "
                   "so that I can fix common issues myself before contacting support.",
             ac=["Given /ui/help, when it opens, then it lists one article per KB article (KB-001 to KB-006) with its symptom.",
                 "Given an article, when I open it, then I see the symptom, cause and resolution, and not the internal Tier 1 routing steps.",
                 "Given an unknown article id, when I open it, then I get a 404 page with a link back to the Help Center."],
             reach=kb_reach, reach_source=f"tickets in the {len(kb_themes)} themes that match a KB article (similarity >= 0.45)",
             impact=0.5, conf=0.5, effort=1, status="Done (v1.1.0)"),
        dict(id="US-09", incident=None, theme="(incident-week tickets)",
             title="Known issues page with workarounds and status",
             story="As a client user, I want to check a list of known issues with their workaround and status, "
                   "so that I do not raise a duplicate ticket while a fix is in progress.",
             ac=["Given /ui/known-issues, when it opens, then every known issue shows its status, affected area, workaround and related KB article.",
                 "Given an issue that is fixed, when I view it, then its status says Resolved with the change id.",
                 "Given an open issue, when I view it, then its status says Open with a workaround."],
             reach=linked_incident_week, reach_source="incident-week tickets in incident-linked themes (repeat reports during an outage)",
             impact=1, conf=0.5, effort=1, status="Done (v1.1.0)"),
        dict(id="US-10", incident=None, theme="Feature requests (alerts, export, year)",
             title="Alert before an employee reaches 183 days",
             story="As a client mobility manager, I want an alert when an employee is approaching 183 days in a country, "
                   "so that we can plan travel before a tax threshold is crossed.",
             ac=["Given an employee at or above a configurable warning level (for example 150 days), when the nightly job runs, then the firm admin is notified once.",
                 "Given an employee below the warning level, when the job runs, then no alert is sent."],
             reach=n("Feature requests (alerts, export, year)"), reach_source="tickets in theme 'Feature requests (alerts, export, year)' (mixed requests; low confidence)",
             impact=2, conf=0.5, effort=3, status="Backlog"),
    ]
    for s in S:
        s["rice"] = round(s["reach"] * s["impact"] * s["conf"] / s["effort"], 1)
        s["priority"] = "P1" if s["rice"] >= 30 else "P2" if s["rice"] >= 15 else "P3"
    return S


def write_md(S: list[dict]) -> str:
    ranked = sorted(S, key=lambda s: -s["rice"])
    L = ["# User stories and prioritised backlog", "",
         "Derived from the feedback themes (`feedback_themes.md`) and the six incidents. Generated by `python -m triage_lab.backlog` "
         "from `feedback_themes.json`, so reach numbers match the analysis.", "",
         "RICE = Reach x Impact x Confidence / Effort. Reach = tickets in the related theme(s), Sep-Dec 2026 (source per story below). "
         "Impact 0.25 / 0.5 / 1 / 2 / 3; Confidence 0.5 / 0.8 / 1.0; Effort in person-weeks. Priority: P1 if RICE >= 30, P2 if >= 15, else P3.", "",
         "## Prioritised backlog", "",
         "| Rank | ID | Story | Incident | Reach | Impact | Confidence | Effort | RICE | Priority | Status |",
         "|---:|---|---|---|---:|---:|---:|---:|---:|---|---|"]
    for i, s in enumerate(ranked, 1):
        L.append(f"| {i} | {s['id']} | {s['title']} | {s['incident'] or '-'} | {s['reach']} | {s['impact']} | {s['conf']:.0%} | "
                 f"{s['effort']} | **{s['rice']}** | {s['priority']} | {s['status']} |")
    L += ["", "Notes:", "",
          "- US-01 to US-06 were delivered as incident fixes in v1.0.0. They are written as stories so that the requirement, "
          "its acceptance criteria and its regression tests are traceable (see `../test_plan.md`).",
          "- US-07 ranks P3 on RICE, because only a small how-to theme was measured, but it shipped in v1.1.0 with US-08 and US-09. "
          "It is cheap (0.5 person-weeks) and shares their help content.",
          "- US-10 stays in the backlog. The feature-request theme mixes several asks (alerts, export, bulk upload, year selector), "
          "so confidence is 50%.", "",
          "Reach sources:", ""]
    L += [f"- {s['id']}: {s['reach']} = {s['reach_source']}." for s in S]
    L += ["", "## Stories and acceptance criteria", ""]
    for s in S:
        L += [f"### {s['id']} {s['title']}", "", s["story"], "",
              f"Theme: {s['theme']}. Incident: {s['incident'] or 'none'}. RICE {s['rice']} ({s['priority']}). Status: {s['status']}.", "",
              "Acceptance criteria:", ""]
        for i, a in enumerate(s["ac"], 1):
            L.append(f"{i}. " + a.replace("Given ", "**Given** ", 1).replace(", when ", ", **when** ", 1).replace(", then ", ", **then** ", 1))
        L.append("")
    return "\n".join(L)


def main() -> list[dict]:
    S = stories()
    OUT_MD.write_text(write_md(S), encoding="utf-8", newline="\n")
    OUT_JSON.write_text(json.dumps(S, indent=2) + "\n", encoding="utf-8", newline="\n")
    for s in sorted(S, key=lambda s: -s["rice"]):
        print(s["id"], s["rice"], s["priority"], s["reach"], s["title"])
    return S


if __name__ == "__main__":
    main()
