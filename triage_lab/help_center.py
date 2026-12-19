"""In-app Help Center and Known issues pages, built from the KB articles in docs/kb.

Customer-facing articles show Symptom, Cause and Resolution. The internal "Tier 1: resolve or route"
section of each KB article is never rendered.
"""
from __future__ import annotations

import html
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "docs" / "kb"
PUBLIC_SECTIONS = ("Symptom", "Cause in plain language", "Resolution")
SECTION_TITLES = {"Symptom": "What you see", "Cause in plain language": "Why it happens", "Resolution": "How to fix it"}

# Status of each issue. Resolved ones come from the incident records (all closed with a change id);
# the two open ones are real current limitations of the web page (see tests/test_ui_help_e2e.py).
KNOWN_ISSUES = [
    dict(id="KI-001", kb="KB-001", incident="INC-001", status="Resolved", change="CHG-001", area="API integrations"),
    dict(id="KI-002", kb="KB-002", incident="INC-002", status="Resolved", change="CHG-002", area="Partner feeds"),
    dict(id="KI-003", kb="KB-003", incident="INC-003", status="Resolved", change="CHG-003", area="SFTP loads and 183-day report"),
    dict(id="KI-004", kb="KB-004", incident="INC-004", status="Resolved", change="CHG-004", area="Web page: travel form"),
    dict(id="KI-005", kb="KB-005", incident="INC-005", status="Resolved", change="CHG-005", area="Days-in-country report"),
    dict(id="KI-006", kb="KB-006", incident="INC-006", status="Resolved", change="CHG-006", area="Travel history"),
    dict(id="KI-007", kb="KB-001", incident=None, status="Open", change=None, area="Web page: sign-in",
         title="Actions fail with Error 401: AUTH_EXPIRED after 60 minutes on the page",
         workaround="The page does not renew your access token. Click <strong>Get token</strong> again, then repeat the action. "
                    "Nothing you submitted before the error is lost."),
    dict(id="KI-008", kb=None, incident=None, status="Open", change=None, area="Web page: days per country",
         title="Days per country always shows the current report year (2026)",
         workaround="The web page has no year selector yet. For another year, call "
                    "<code>GET /employees/{id}/travel?year=YYYY</code> from your integration or ask support for the report."),
]


def _inline(text: str) -> str:
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    return t


def md_to_html(md: str) -> str:
    """Tiny Markdown subset: paragraphs, '*'/'-' bullets, numbered lists, `code`, **bold**."""
    out, para, kind = [], [], None

    def flush_para():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    def close_list():
        nonlocal kind
        if kind:
            out.append(f"</{kind}>")
            kind = None

    for line in md.splitlines():
        s = line.strip()
        m_ul = re.match(r"^[*-]\s+(.*)", s)
        m_ol = re.match(r"^\d+\.\s+(.*)", s)
        if m_ul or m_ol:
            flush_para()
            want = "ul" if m_ul else "ol"
            if kind != want:
                close_list()
                out.append(f"<{want}>")
                kind = want
            out.append("<li>" + _inline((m_ul or m_ol).group(1)) + "</li>")
        elif not s:
            flush_para()
            close_list()
        elif kind and line.startswith(" "):
            out[-1] = out[-1][:-5] + " " + _inline(s) + "</li>"   # continuation of a list item
        else:
            close_list()
            para.append(s)
    flush_para()
    close_list()
    return "\n".join(out)


def parse_kb(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    first, _, rest = text.partition("\n")
    m = re.match(r"#\s*(KB-\d{3})\s*-\s*(.*)", first)
    kb_id, title = m.group(1), m.group(2).strip()
    title = re.sub(r'^"([^"]+)"', r"\1", title)
    applies = re.search(r"\*\*Applies to:\*\*\s*(.*?)\s*\*\*Related incident:\*\*\s*(.*)", rest)
    sections = {}
    for block in re.split(r"^## ", rest, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        sections[head.strip()] = body.strip()
    return dict(id=kb_id, slug=path.stem, title=title,
                applies_to=applies.group(1).rstrip(".") if applies else "",
                related=applies.group(2).rstrip(".") if applies else "",
                sections={k: sections[k] for k in PUBLIC_SECTIONS if k in sections})


@lru_cache(maxsize=1)
def articles() -> tuple[dict, ...]:
    return tuple(parse_kb(p) for p in sorted(KB_DIR.glob("KB-*.md")))


def article(kb_id: str) -> dict | None:
    return next((a for a in articles() if a["id"].lower() == kb_id.lower()), None)


def known_issues() -> list[dict]:
    rows = []
    for ki in KNOWN_ISSUES:
        r = dict(ki)
        a = article(ki["kb"]) if ki["kb"] else None
        if ki["status"] == "Resolved":
            r["title"] = a["title"]
            r["workaround"] = md_to_html(a["sections"]["Resolution"])
            r["status_text"] = f"Resolved ({ki['change']})"
        else:
            r["status_text"] = "Open - workaround available"
        rows.append(r)
    return rows


def _page(title: str, active: str, body: str) -> str:
    nav = "".join(
        f'<a href="{href}"{" aria-current=page" if key == active else ""}>{label}</a>'
        for key, href, label in (("app", "/ui", "Travel days"), ("help", "/ui/help", "Help Center"),
                                 ("ki", "/ui/known-issues", "Known issues")))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} - MobilityTrack (fictional)</title>
  <link rel="stylesheet" href="/ui/styles.css">
</head>
<body>
  <header>
    <h1>MobilityTrack</h1>
    <p class="sub">{html.escape(title)}</p>
    <nav class="topnav" aria-label="Help">{nav}</nav>
  </header>
  <main>
{body}
  </main>
</body>
</html>
"""


def help_index_html() -> str:
    items = "\n".join(
        f'      <li class="kb-item" data-kb="{a["id"]}"><a href="/ui/help/{a["id"]}">{html.escape(a["title"])}</a>'
        f'<div class="muted">{a["id"]} - applies to {_inline(a["applies_to"])}</div></li>'
        for a in articles())
    body = f"""    <section class="card">
      <h2>How-to articles</h2>
      <p class="muted">Fix common problems yourself. Each article explains what you see, why it happens and how to fix it.
      Still stuck? Check <a href="/ui/known-issues">Known issues</a>, then contact support with the error code and request id.</p>
      <ul class="kb-list" id="kb-list">
{items}
      </ul>
    </section>"""
    return _page("Help Center", "help", body)


def help_article_html(a: dict) -> str:
    parts = [f"<h2>{SECTION_TITLES[k]}</h2>\n{md_to_html(v)}" for k, v in a["sections"].items()]
    body = f"""    <section class="card article" id="article" data-kb="{a["id"]}">
      <p><a href="/ui/help">&larr; Help Center</a></p>
      <h2 class="title">{a["id"]}: {html.escape(a["title"])}</h2>
      <p class="muted">Applies to {_inline(a["applies_to"])}.</p>
{chr(10).join(parts)}
    </section>"""
    return _page(a["title"], "help", body)


def help_not_found_html(kb_id: str) -> str:
    body = f"""    <section class="card">
      <h2>Article not found</h2>
      <p>There is no help article called {html.escape(kb_id)}. <a href="/ui/help">Back to the Help Center</a>.</p>
    </section>"""
    return _page("Article not found", "help", body)


def known_issues_html() -> str:
    rows = []
    for k in known_issues():
        cls = "resolved" if k["status"] == "Resolved" else "open"
        kb = f'<a href="/ui/help/{k["kb"]}">{k["kb"]}</a>' if k["kb"] else "-"
        rows.append(
            f'        <tr class="ki-row" data-status="{k["status"]}" id="{k["id"]}">'
            f'<td>{k["id"]}</td><td><strong>{html.escape(k["title"])}</strong><div class="muted">{k["area"]}</div></td>'
            f'<td><span class="badge {cls}">{k["status_text"]}</span></td><td class="workaround">{k["workaround"]}</td>'
            f"<td>{kb}</td></tr>")
    n_open = sum(k["status"] == "Open" for k in KNOWN_ISSUES)
    body = f"""    <section class="card">
      <h2>Known issues</h2>
      <p class="muted">{len(KNOWN_ISSUES)} issues: {n_open} open, {len(KNOWN_ISSUES) - n_open} resolved. Check here before raising a ticket.</p>
      <table class="ki" id="ki-table">
        <thead><tr><th>ID</th><th>Issue</th><th>Status</th><th>Workaround</th><th>Help</th></tr></thead>
        <tbody>
{chr(10).join(rows)}
        </tbody>
      </table>
    </section>"""
    return _page("Known issues", "ki", body)
