# -*- coding: utf-8 -*-
"""R251：浅色独立页收壳 + 商机整删除 + 本机信任开关落库。

只验"地址跳对没跳对""页面还在不在""开关读写是否生效"，不碰外网。
合集意图：工作台以外不该再有能点进去的浅色页；商机不该再有半个身子留在仓库里。
"""
import pytest


@pytest.fixture(scope="module")
def client(app):
    from fastapi.testclient import TestClient
    return TestClient(app, follow_redirects=False)


LEGACY = [
    ("/static/app.html", "/hud/home.html"),
    ("/app.html", "/hud/home.html"),
    ("/static/admin.html", "/hud/admin.html"),
    ("/admin.html", "/hud/admin.html"),
    ("/static/inbox.html", "/hud/inbox.html"),
    ("/inbox.html", "/hud/inbox.html"),
    ("/static/invoices.html", "/hud/finance.html"),
    ("/invoices.html", "/hud/finance.html"),
    ("/static/index.html", "/hud/home.html"),
    ("/static/dashboard.html", "/hud/home.html"),
    ("/static/licensing.html", "/hud/pay.html"),
    ("/static/compliance.html", "/hud/finance.html"),
    ("/static/rules.html", "/hud/settings.html"),
    ("/static/universe.html", "/hud/universe3d.html?enter=1"),
    ("/static/world_runner.html", "/hud/universe3d.html?enter=1"),
]


@pytest.mark.parametrize("old,new", LEGACY)
def test_legacy_pages_redirect_into_workbench(client, old, new):
    r = client.get(old)
    assert r.status_code == 307, (old, r.status_code)
    assert r.headers["location"].endswith(new), (old, r.headers["location"])


def test_new_pages_exist(client):
    for p in ("/hud/admin.html", "/hud/settings.html", "/hud/inbox.html",
              "/login.html", "/reset.html", "/offline.html"):
        assert client.get(p).status_code == 200, p
    # admin 页必须引同一套导航（否则又是个"掉出工作台"的页）
    html = client.get("/hud/admin.html").text
    assert "/hud/nav.js" in html and "审批与举报" in html


def test_crm_page_and_api_are_gone(client):
    r = client.get("/hud/crm.html")
    assert r.status_code == 307 and r.headers["location"].endswith("/hud/mail.html")
    assert client.get("/api/crm/pipelines").status_code == 404


def test_unknown_legacy_page_still_404(client):
    assert client.get("/static/nope.html").status_code == 404


def test_local_trust_toggle_persists(client):
    j = client.get("/api/local-trust").json()
    assert j["ok"] and j["enabled"] is True

    off = client.post("/api/local-trust", json={"enabled": False}).json()
    assert off["ok"] and off["enabled"] is False and off["source"] == "setting"
    assert client.get("/api/local-trust").json()["enabled"] is False

    on = client.post("/api/local-trust", json={"enabled": True}).json()
    assert on["ok"] and on["enabled"] is True
    assert client.get("/api/local-trust").json()["enabled"] is True


def test_local_trust_rejects_bad_value(client):
    r = client.post("/api/local-trust", json={"enabled": "yes"})
    assert r.status_code == 200 and r.json()["ok"] is False
