"""Upgrade dialog link: opened by the backend in the system browser."""

from app.api import admin_routes


def test_upgrade_open_uses_fixed_product_url(client, auth, monkeypatch):
    opened = []
    monkeypatch.setattr(
        admin_routes.webbrowser,
        "open_new_tab",
        lambda url: opened.append(url) or True,
    )
    response = client.post("/api/upgrade/open", headers=auth)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "opened": True,
        "url": "https://syftnex.com/product/hr-payroll/",
    }
    assert opened == ["https://syftnex.com/product/hr-payroll/"]


def test_upgrade_open_requires_login(client, monkeypatch):
    monkeypatch.setattr(
        admin_routes.webbrowser, "open_new_tab", lambda url: True
    )
    response = client.post("/api/upgrade/open")
    assert response.status_code == 401


def test_upgrade_open_reports_browser_failure(client, auth, monkeypatch):
    monkeypatch.setattr(
        admin_routes.webbrowser, "open_new_tab", lambda url: False
    )
    response = client.post("/api/upgrade/open", headers=auth)
    assert response.status_code == 200, response.text
    assert response.json()["opened"] is False
