# -*- coding: utf-8 -*-
r"""R221 取证：一切都在工作台里显示，不弹浏览器窗口。

用户原话：「不要显示浏览器外观都要在工作台里边显示」。
以前只有 home.html / universe3d.html 引了 win.js，其它页面点 target="_blank" 或 window.open
就直接弹浏览器的标签/窗口（露出地址栏、标签条）。这一轮改成：
  - nav.js 给每个 HUD 页面自动注入 win.js（WBWin 全站可用）；
  - 捕获 a[target=_blank] 与跨源绝对链接的点击，改在工作台浮窗里开；
  - 接管 window.open(...)；
  - 浮窗底栏不再显示 URL（地址栏是浏览器的东西）。

检测点：
  1) 多个页面都带上了 WBWin
  2) 真实点击 target=_blank 链接后：浏览器页数不增加、WBWin.count()==1、iframe.src 正确
  3) window.open 被接管：页数不增加、窗口数 +1
  4) 浮窗里没有地址栏（.fb .u 不存在、.fb 文本不含 http）
  5) 站内菜单导航不受影响（仍在本页跳转，不开浮窗）
  6) Esc 关窗仍可用
  7) 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8031"
USER, PWD = "r221demo", "r221-demo-pass"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    pages = ["index.html", "mail.html", "plugins.html", "universe.html", "home.html"]
    have = {}
    errs = []
    with wb_session(width=1500, height=1000, tag="r221") as s:
        pg = s.page
        pg.on("pageerror", lambda e: errs.append(str(e)))

        for p in pages:
            pg.goto(f"{BASE}/hud/{p}?token={token}", wait_until="domcontentloaded")
            pg.wait_for_timeout(1200)
            have[p] = pg.evaluate("() => !!(window.WBWin && window.WBWin.openUrl)")

        say(all(have.values()), "每个 HUD 页面都自动带上了工作台浮窗能力（nav.js 注入 win.js）",
            "，".join(f"{k}={('有' if v else '缺')}" for k, v in have.items()))

        # ---- 真实点击：驾驶舱里的 /node/info（target=_blank） ----
        pg.goto(f"{BASE}/hud/index.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_timeout(1500)
        ctx = pg.context
        before = len(ctx.pages)
        pg.evaluate("() => { const a = document.querySelector('a[href=\"/node/info\"]'); a.click(); }")
        pg.wait_for_timeout(900)
        after = len(ctx.pages)
        cnt = pg.evaluate("() => window.WBWin.count()")
        info = pg.evaluate("""() => {
            const w = document.querySelector('.wbw');
            if (!w) return null;
            const f = w.querySelector('iframe');
            return {title: w.querySelector('.h b').textContent,
                    src: f ? f.getAttribute('src') : null,
                    hasBar: !!w.querySelector('.fb .u'),
                    foot: (w.querySelector('.fb') || {}).textContent || ''};
        }""")
        say(after == before and cnt == 1 and info and (info["src"] or "").endswith("/node/info"),
            "点击 target=_blank 链接：在工作台浮窗里打开，没有新浏览器标签",
            f"浏览器页数 {before}→{after}，浮窗数 {cnt}，iframe.src={info['src'] if info else None}")

        say(info and not info["hasBar"] and "http" not in info["foot"].lower(),
            "浮窗里没有地址栏（.fb 不显示 URL）",
            f"hasBar={info['hasBar'] if info else None}，底栏文案=「{info['foot'].strip() if info else ''}」")

        s.shot("r221-a-inside-window")

        # ---- window.open 接管 ----
        before = len(ctx.pages)
        pg.evaluate("() => window.open('https://example.com/r221-probe', '_blank', 'noopener')")
        pg.wait_for_timeout(800)
        after = len(ctx.pages)
        cnt2 = pg.evaluate("() => window.WBWin.count()")
        src2 = pg.evaluate("() => { const a=[...document.querySelectorAll('.wbw iframe')]; "
                           "return a.length ? a[a.length-1].getAttribute('src') : null; }")
        say(after == before and cnt2 == 2, "window.open 被接管：也在浮窗里开，没有新浏览器标签",
            f"浏览器页数 {before}→{after}，浮窗数 {cnt2}，src={src2}")

        # ---- 站内导航不受影响 ----
        pg.evaluate("() => window.WBWin.closeAll()")
        pg.wait_for_timeout(300)
        pg.click('#hudNav a.item[href$="files.html"]')
        pg.wait_for_timeout(1400)
        url = pg.url
        cnt3 = pg.evaluate("() => window.WBWin.count()")
        say(url.endswith("/hud/files.html") and cnt3 == 0,
            "站内菜单导航不受影响（仍在本页跳转，不开浮窗）", f"当前地址 {url.split('/')[-1]}，浮窗数 {cnt3}")

        # ---- 浮窗里的页面不再套一层工作台（嵌入模式） ----
        pg.evaluate("() => window.WBWin.openUrl('/hud/mail.html', '邮件')")
        pg.wait_for_timeout(1200)
        emb = pg.evaluate("""() => {
            const w = document.querySelector('.wbw');
            const f = w && w.querySelector('iframe');
            if (!f || !f.contentDocument) return null;
            const d = f.contentDocument;
            const b = d.body;
            return {nav: !!d.getElementById('hudNav'),
                    pad: (b ? getComputedStyle(b).paddingLeft : '?'),
                    brand: d.documentElement.dataset.wbEmbed || ''};
        }""")
        say(emb and not emb["nav"] and emb["pad"] in ("0px", "0"),
            "浮窗里的页面不再套一层工作台导航（嵌入模式收起侧栏与顶部让位）",
            f"有 #hudNav={emb['nav'] if emb else '取不到'}，body padding-left={emb['pad'] if emb else '-'}，"
            f"data-wb-embed={emb['brand'] if emb else '-'}")
        s.shot("r221-b-nested-page")
        c_before = pg.evaluate("() => window.WBWin.count()")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
        c_after = pg.evaluate("() => window.WBWin.count()")
        say(c_before == 1 and c_after == 0, "Esc 关掉最上层浮窗", f"{c_before} → {c_after}")

        say(len(errs) == 0, "全程无 JS 报错", "; ".join(errs[:2]))

    for line in OUT:
        print(line)
    print("RESULT " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
