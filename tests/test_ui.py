"""INC-004 regression: every element id the UI script looks up exists in the page."""
import re


def _ids(client):
    html = client.get("/ui").text
    js = client.get("/ui/app.js").text
    page_ids = set(re.findall(r'id="([^"]+)"', html))
    script_ids = set(re.findall(r'getElementById\("([^"]+)"\)', js))
    return page_ids, script_ids


def test_script_ids_exist_in_page(client):
    page_ids, script_ids = _ids(client)
    assert "submit-btn" in script_ids
    assert script_ids <= page_ids, script_ids - page_ids


def test_inc004_fault_detected_by_same_check(client, monkeypatch):
    monkeypatch.setenv("INJECT_FAULTS", "INC-004")
    page_ids, script_ids = _ids(client)
    assert script_ids - page_ids == {"submitBtn"}


def test_ui_assets_served(client):
    assert client.get("/ui").headers["content-type"].startswith("text/html")
    assert client.get("/ui/styles.css").status_code == 200
    assert client.get("/ui/app.js").headers["cache-control"] == "no-store"
