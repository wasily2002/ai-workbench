"""R35：工作台"外壳"的回归测试。

这一轮是产品级的巡检修复：14 个页面各写了一条导航、控制台页开箱 401、
favicon 一直 404、图书馆切换器把「我的图书馆」写两遍。都是"看起来是小毛病、
但每个用户每页都会撞到"的东西，所以要留住。
"""
import os
import re

import pytest

HUD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hud")
# R263：index / micro / entity 三页已物理删除，从这份「现役页面」清单里去掉
PAGES = ["copilot", "evolve", "files", "indoor", "universe",
         "universe3d", "planet", "plugins", "market", "control", "world", "world3d",
         "status", "mail", "chain3d", "settings", "pay", "site", "home", "group",
         "model3d", "games", "inbox", "finance", "mailchat"]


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
    # R242：目录收成 3 组 14 项后，必须仍在导航里的核心页
    # R251：`/static/app.html`（旧浅色外壳）已摘掉，换成工作台内的「审批与举报」
    for item in ("universe3d.html", "copilot.html", "evolve.html",
                 "chain3d.html", "market.html", "admin.html", "finance.html"):
        assert item in js, f"导航里缺 {item}"
    assert "/static/app.html" not in js, "旧浅色外壳还挂在菜单里"
    # R237：函数改名后这里一直挂着旧名 shiftTopLayers，属于测试跟不上实现
    assert "hudnav-pad" in js and "shiftEdgeLayers" in js, "满高页/全屏页的自适应逻辑没了"


# R242：用户点名从菜单撤下的页。它们仍能通过老链接打开，但导航里不该再占位置，
# 并且在页面顶部要有一条「这页是什么、搬去哪了」的说明（hud/js/retired.js）。
# R251：`crm`（商机）已从"撤下"升级为"删除"——页面与 app/crm_api.py 一起清掉，见 test_r251_shell.py。
# R263：`index`（驾驶舱）/ `micro`（微观）/ `entity`（意识体）也升级为**删除**——文件已清，
#       老链接 307 走，见下面 test_retired_pages_are_really_gone。
RETIRED = {
    "universe": "星图",
}


def test_retired_pages_are_really_gone(client):
    """R263：三页不再「留着但进不去」，而是文件都没了；老地址必须 307，不能 404。"""
    for page, target in (("index", "/hud/home.html"),
                         ("micro", "/hud/home.html"),
                         ("entity", "/hud/chain3d.html")):
        assert not os.path.exists(os.path.join(HUD, page + ".html")), f"{page}.html 文件还在"
        r = client.get(f"/hud/{page}.html", follow_redirects=False)
        assert r.status_code in (307, 302), f"/hud/{page}.html 应当跳走而不是 404"
        assert target in r.headers.get("location", ""), f"/hud/{page}.html 跳错地方"
    # `/hud/` 目录地址以前靠 static 的 index.html 兜，现在也要有个落点
    r = client.get("/hud/", follow_redirects=False)
    assert r.status_code in (307, 302), "/hud/ 目录地址不能 404"
    assert "/hud/home.html" in r.headers.get("location", "")
    # 后端引擎还在（世界里的物件摆放、身份登记要用），删的只是页面
    assert os.path.exists(os.path.join(os.path.dirname(HUD), "app", "micro.py"))
    assert os.path.exists(os.path.join(os.path.dirname(HUD), "app", "entity.py"))
    # 页面删了，别处不许还挂着指向它们的链接
    for name in os.listdir(HUD):
        if not name.endswith(".html"):
            continue
        html = read(name)
        for gone in ("/hud/index.html", "/hud/micro.html", "/hud/entity.html"):
            assert gone not in html, f"{name} 还链着已删的 {gone}"


def test_machining_is_gone_not_just_retired(client):
    """R244：加工仿真（CNC 材料/工艺/机床/刀路）不是「撤下」而是**从工作台删除**。

    文件已不存在；老链接必须 307 到首页，不能撞 404；后端路由也不能再挂出来。
    """
    assert not os.path.exists(os.path.join(HUD, "machining.html")), "页面文件还在"
    r = client.get("/hud/machining.html", follow_redirects=False)
    assert r.status_code in (307, 302), "老链接应当跳走，而不是 404"
    assert "/hud/home.html" in r.headers.get("location", "")
    for path in ("/api/machining/catalog", "/api/machining/plan"):
        assert client.get(path).status_code == 404, f"{path} 还挂着 CNC 接口"


def test_status_page_lives_inside_the_shell(client):
    """R245：状态页不再是浅色独立页，而是工作台里的一页；老地址 307 过去。

    旧 `web/status.html` 没有左侧菜单、也不在工作台里，点进来像掉出了工作台。
    现在本体是 `hud/status.html`（带统一外壳），`/status.html` 与 `/static/status.html`
    两条历史地址必须跳过去，不能 404、也不能再送出旧页面。
    """
    assert not os.path.exists(os.path.join(os.path.dirname(HUD), "web", "status.html")), \
        "旧的状态页还在"
    page = read("status.html")
    for need in ('id="hudNav"', "nav.js", "运行状态"):
        assert need in page, f"hud/status.html 缺 {need}"
    for old in ("/status.html", "/static/status.html"):
        r = client.get(old, follow_redirects=False)
        assert r.status_code in (307, 302), f"{old} 没有跳转"
        assert "/hud/status.html" in r.headers.get("location", ""), f"{old} 跳错地方"


def test_every_hud_page_keeps_the_left_nav(client):
    """R245：左侧菜单必须「一致存在」—— hud 下每个页面都要挂统一导航与小窗接管。

    以前只有 PAGES 里列的 14 个页面被测到，后来新增的邮件/门牌号链/设置/收银台/主页屏
    全在测试覆盖之外，于是「有的页有菜单、有的页没有」这种不一致能一直活着。
    """
    missing = []
    for name in sorted(os.listdir(HUD)):
        if not name.endswith(".html"):
            continue
        html = read(name)
        if 'id="hudNav"' not in html or "nav.js" not in html:
            missing.append(name)
    assert not missing, f"这些页面没有左侧导航：{missing}"


def test_blank_target_is_always_intercepted(client):
    """R245：不许出现「点一下就弹真浏览器」。

    hud 里允许写 `target="_blank"`，但前提是页面引了 nav.js —— nav.js 会加载 win.js，
    把新窗口/站外链接都改到工作台浮窗里打开（R221 的接管点）。没引 nav.js 的页面写了
    `target="_blank"` 就真的会弹出浏览器。
    """
    offenders = []
    for name in sorted(os.listdir(HUD)):
        if not name.endswith(".html"):
            continue
        html = read(name)
        if 'target="_blank"' in html and "nav.js" not in html:
            offenders.append(name)
    assert not offenders, f"这些页面的新窗口链接没被接管：{offenders}"


def test_nav_links_cover_every_page(client):
    """导航里必须能走到每一个**现役**功能页，否则用户进了某页就出不去；撤下的页反过来。"""
    js = client.get("/hud/nav.js").text
    # pay（收银台，从群聊/报价跳进来）与 site（主页屏，从首页进）是**上下文页**，
    # 不给它们单独的菜单项；world3d 是被 iframe 装的世界页，同样不进菜单。
    CONTEXT_PAGES = ("world3d", "pay", "site")
    live = [p for p in PAGES if p not in CONTEXT_PAGES and p not in RETIRED]
    for page in live:
        assert f"{page}.html" in js, f"导航里进不到 {page}.html"
    for page in RETIRED:
        assert f"'{page}.html'" not in js, f"{page}.html 已撤下，不该还挂在菜单里"


@pytest.mark.parametrize("page", sorted(RETIRED))
def test_retired_pages_explain_themselves(client, page):
    html = read(page + ".html")
    assert "/hud/js/retired.js" in html, f"{page} 撤下后没有说明条，老链接点进来还是一页莫名其妙"
    r = client.get("/hud/js/retired.js")
    assert r.status_code == 200
    assert f"'{page}.html'" in r.text, f"retired.js 没写 {page} 的去向"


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
