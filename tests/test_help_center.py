"""Help Center and Known issues routes (US-08, US-09) and tooltip markup (US-07)."""
import re

from triage_lab import help_center


def test_help_center_lists_every_kb_article(client):
    r = client.get("/ui/help")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    ids = re.findall(r'data-kb="(KB-\d{3})"', r.text)
    assert ids == [f"KB-00{i}" for i in range(1, 7)]


def test_article_shows_public_sections_only(client):
    for a in help_center.articles():
        r = client.get(f"/ui/help/{a['id']}")
        assert r.status_code == 200
        for heading in ("What you see", "Why it happens", "How to fix it"):
            assert heading in r.text
        assert "Tier 1" not in r.text and "route to" not in r.text and "runbook" not in r.text.lower()


def test_unknown_article_is_404_with_link_back(client):
    r = client.get("/ui/help/KB-999")
    assert r.status_code == 404 and 'href="/ui/help"' in r.text


def test_article_html_is_escaped():
    out = help_center.md_to_html("* send `<script>` **now**")
    assert out == "<ul>\n<li>send <code>&lt;script&gt;</code> <strong>now</strong></li>\n</ul>"


def test_known_issues_page(client):
    r = client.get("/ui/known-issues")
    assert r.status_code == 200
    rows = re.findall(r'<tr class="ki-row" data-status="(\w+)" id="(KI-\d{3})"', r.text)
    assert len(rows) == len(help_center.KNOWN_ISSUES) == 8
    assert sum(s == "Resolved" for s, _ in rows) == 6 and sum(s == "Open" for s, _ in rows) == 2
    for chg in range(1, 7):
        assert f"Resolved (CHG-00{chg})" in r.text
    for k in help_center.known_issues():
        assert k["workaround"].strip() and k["title"].strip()


def test_every_field_and_action_has_help(client):
    page = client.get("/ui").text
    controls = re.findall(r'<(?:input|select|button)[^>]*\bid="([\w-]+)"', page)
    helped = set(re.findall(r'class="help" data-for="([\w-]+)"', page))
    assert controls and set(controls) <= helped
    assert {"col-country", "col-days", "col-flag"} <= helped
    assert len(re.findall(r'class="help"[^>]*data-help="[^"]{20,}"', page)) == len(helped)
    assert client.get("/ui/help.js").status_code == 200
