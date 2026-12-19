"""Browser tests (Playwright, Chromium) for in-app help: tooltips, Help Center, Known issues.

A real uvicorn server runs in a thread inside the moto-mocked `lab` fixture, so the page talks to the
same API as production code paths. Run: python -m pytest tests/test_ui_help_e2e.py
"""
from __future__ import annotations

import socket
import threading
import time

import pytest
import uvicorn

playwright_sync = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with playwright_sync.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def base_url(lab):
    from triage_lab.api import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5)


@pytest.fixture
def page(browser, base_url):
    ctx = browser.new_context(base_url=base_url)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    yield pg
    ctx.close()
    assert errors == [], errors


def test_every_field_and_action_has_a_help_icon(page):
    page.goto("/ui")
    controls = page.locator("main input, main select, main button")
    ids = [controls.nth(i).get_attribute("id") for i in range(controls.count())]
    assert len(ids) == 11
    for cid in ids + ["col-country", "col-days", "col-flag"]:
        icon = page.locator(f'.help[data-for="{cid}"]')
        assert icon.count() == 1, cid
        assert icon.is_visible(), cid
        assert icon.get_attribute("role") == "button" and icon.get_attribute("tabindex") == "0"


def test_tooltip_on_hover_and_focus_and_escape(page):
    page.goto("/ui")
    tip = page.locator("#help-tip")
    assert tip.is_hidden()
    page.hover('.help[data-for="start-date"]')
    assert tip.is_visible() and "DD-MM-YYYY" in tip.inner_text()
    page.mouse.move(0, 0)
    assert tip.is_hidden()
    page.focus('.help[data-for="login-btn"]')
    assert tip.is_visible() and "AUTH_EXPIRED" in tip.inner_text()
    assert page.get_attribute('.help[data-for="login-btn"]', "aria-describedby") == "help-tip"
    page.keyboard.press("Escape")
    assert tip.is_hidden()


def test_keyboard_user_can_tab_to_help(page):
    page.goto("/ui")
    page.focus("#client-id")
    page.keyboard.press("Shift+Tab")
    assert page.evaluate("document.activeElement.dataset.for") == "client-id"
    assert page.locator("#help-tip").is_visible()


def test_clicking_help_in_label_keeps_focus_on_icon(page):
    page.goto("/ui")
    page.click('.help[data-for="purpose"]')
    assert page.evaluate("document.activeElement.id") != "purpose"
    assert "80 characters" in page.inner_text("#help-tip")


def test_existing_flows_still_work_with_help(page):
    page.goto("/ui")
    page.click("#login-btn")
    page.wait_for_selector("#login-status.ok")
    page.select_option("#country", "SG")
    page.click("#submit-btn")
    page.wait_for_selector("#submit-status.ok")
    assert page.inner_text("#submit-status").startswith("Saved TR-")
    page.click("#lookup-btn")
    page.wait_for_selector("#days-table tbody tr")
    rows = page.locator("#days-table tbody tr").all_inner_texts()
    assert any(r.startswith("SG") for r in rows) and any(r.startswith("US") for r in rows)


def test_help_center_lists_articles_and_opens_one(page):
    page.goto("/ui")
    page.click("#nav-help")
    page.wait_for_url("**/ui/help")
    items = page.locator("#kb-list li")
    assert items.count() == 6
    page.click("text=Clicking Submit on the travel form does nothing")
    page.wait_for_url("**/ui/help/KB-004")
    art = page.locator("#article")
    assert art.get_attribute("data-kb") == "KB-004"
    headings = page.locator("#article h2").all_inner_texts()
    assert headings[1:] == ["What you see", "Why it happens", "How to fix it"]
    assert "Tier 1" not in art.inner_text()
    page.click("#article >> text=Help Center")
    page.wait_for_url("**/ui/help")


def test_known_issues_page_shows_status_and_workarounds(page):
    page.goto("/ui")
    page.click("#nav-known-issues")
    page.wait_for_url("**/ui/known-issues")
    rows = page.locator("tr.ki-row")
    assert rows.count() == 8
    assert page.locator('tr.ki-row[data-status="Open"]').count() == 2
    for i in range(rows.count()):
        assert rows.nth(i).locator("td.workaround").inner_text().strip()
        assert rows.nth(i).locator(".badge").inner_text().strip()
    page.click("#KI-004 >> text=KB-004")
    page.wait_for_url("**/ui/help/KB-004")


def test_known_issue_ki007_expired_token_reproduces(page):
    """KI-007 is real: the page does not renew an expired token; Get token is the workaround."""
    page.goto("/ui")
    page.evaluate("""async () => {
        const r = await fetch('/auth/token', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({client_id: 'ald-admin', client_secret: 'ald-admin-demo', expires_in: 1})});
        accessToken = (await r.json()).access_token;
    }""")
    time.sleep(2.2)
    page.click("#lookup-btn")
    page.wait_for_selector("#days-table tbody tr")
    assert "401: AUTH_EXPIRED" in page.inner_text("#days-table tbody")
    page.click("#login-btn")          # documented workaround
    page.wait_for_selector("#login-status.ok")
    page.click("#lookup-btn")
    page.wait_for_function("!document.querySelector('#days-table tbody').innerText.includes('401')")
    assert page.locator("#days-table tbody tr").count() >= 1
