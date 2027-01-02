"""R35：工作台"外壳"的回归测试。

这一轮是产品级的巡检修复：14 个页面各写了一条导航、控制台页开箱 401、
favicon 一直 404、图书馆切换器把「我的图书馆」写两遍。都是"看起来是小毛病、
但每个用户每页都会撞到"的东西，所以要留住。
"""
import os
import re

import pytest

HUD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hud")
PAGES = ["index", "copilot", "evolve", "files", "indoor", "micro", "universe",
         "universe3d", "planet", "plugins", "market", "control", "world", "world3d"]


def read(name):
    with open(os.path.join(HUD, name), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("page", PAGES)
def test_every_page_uses_the_shared_nav(client, page):
    html = read(page + ".html")
    assert '<nav id="hudNav"></nav>' in html, f"{page} 没挂统一导航占位"
    # R237：universe3d 走的是动态加载（?embed=1 时不加载），只钉「引了 nav.js」这件事
    assert "nav.js" in html, f"{page} 没引 nav.js"
    # 不能再有手写的导航条目（旧的 active/on 混用就是从这来的）
    assert not re.search(r'<nav(?![^>]*id="hudNav")', html), f"{page} 还有手写 <nav>"


def test_nav_js_is_served_and_single_source(client):
    r = client.get("/hud/nav.js")
    assert r.status_code == 200
    js = r.text
    for item in ("index.html", "universe3d.html", "copilot.html", "evolve.html", "/static/app.html"):
        assert item in js, f"导航里缺 {item}"
    # R237：函数改名后这里一直挂着旧名 shiftTopLayers，属于测试跟不上实现
    assert "hudnav-pad" in js and "shiftEdgeLayers" in js, "满高页/全屏页的自适应逻辑没了"


def test_nav_links_cover_every_page(client):
    """导航里必须能走到每一个功能页，否则用户进了某页就出不去。"""
    js = client.get("/hud/nav.js").text
    for page in PAGES:
        if page in ("world3d",):     # 3D 漫游由图书馆/星球页进入，不占导航位
            continue
        assert f"{page}.html" in js, f"导航里进不到 {page}.html"


def test_favicon_is_not_404(client):
    r = client.get("/favicon.ico")
    assert r.status_code == 200
    assert "<svg" in r.text
    assert "image/svg" in r.headers.get("content-type", "")


def test_app_js_takes_token_from_url_and_sends_bearer(client):
    js = read("app.js")
    assert 'URLSearchParams(location.search).get("token")' in js, "带 token 的链接进来仍会 401"
    assert 'wb_token"' in js
    assert '"Authorization"' in js, "新接口只认 Bearer"


def test_pc_roots_endpoint_makes_console_usable(client):
    # 测试环境的鉴权走 X-User-Id（见 conftest 的 ALLOW_X_USER_ID）
    h = {"X-User-Id": "1"}
    d = client.get("/api/pc/roots", headers=h).json()
    assert d["roots"], "没有任何可访问根，控制台等于没交付"
    assert isinstance(d["defaulted"], bool)
    assert d["commands"], "命令白名单不能是空的"
    # 根内能列，根外要拒
    ok = client.post("/api/pc/ls", json={"path": d["roots"][0]}, headers=h)
    assert ok.status_code == 200 and "items" in ok.json()
    outside = "C:\\Windows" if os.name == "nt" else "/etc"
    bad = client.post("/api/pc/ls", json={"path": outside}, headers=h)
    assert bad.status_code == 403


def test_library_switcher_does_not_repeat_default_suffix(client):
    html = read("world.html")
    assert "worldLabel" in html, "切换器应走统一命名函数"
    assert "' · 我的图书馆'" not in html, "名字本身就叫我的图书馆，再拼一次会重复"
