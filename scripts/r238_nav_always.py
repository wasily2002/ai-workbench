# -*- coding: utf-8 -*-
r"""R238 取证：左侧菜单在每个页面都必须在，内容一律在工作台里开（不弹浏览器）。

用户原话：
  1)「工作台页面左侧菜单要保持存在，现在好多页面都是不显示左侧菜单栏」
  2)「都要在这个工作台中展示内容不要弹出浏览器」

判据（逐页扫 hud/ 下 19 个一级页）：
  A) #hudNav 存在、display!=none、宽度>=150（不是收起态）、左下角一点真的落在导航上
  B) 页面主内容没有压在导航上面（导航矩形内 elementFromPoint 属于 #hudNav）
  C) 站外/新窗口链接不在浏览器里开：点「163 邮箱」→ 出现 .wbw 工作台浮窗，页面数不增加
  D) 世界页（universe3d）落地后左侧菜单仍可见
  E) 全程无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8038"
USER, PWD = "r238demo", "r238-demo-pass"
OUT, ok_all = [], True

PAGES = ["home", "index", "files", "mail", "settings", "crm", "universe", "planet",
         "games", "chain3d", "world", "world3d", "copilot", "group", "indoor", "micro", "model3d",
         "machining", "entity", "evolve", "inbox", "plugins", "market", "control"]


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


PROBE = """() => {
  const nav = document.getElementById('hudNav');
  if (!nav) return {exists: false};
  const cs = getComputedStyle(nav);
  const r = nav.getBoundingClientRect();
  // 导航中线上取三点，看最上层元素是不是导航自己
  const pts = [[40, 120], [40, Math.round(r.height / 2)], [40, Math.max(140, r.height - 160)]];
  const hits = pts.map(([x, y]) => {
    const el = document.elementFromPoint(x, y);
    return !!(el && (el === nav || nav.contains(el)));
  });
  return {exists: true, display: cs.display, visibility: cs.visibility, opacity: cs.opacity,
          z: cs.zIndex, w: Math.round(r.width), h: Math.round(r.height),
          items: nav.querySelectorAll('a.item').length, hits};
}"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    bad_nav, bad_hit = [], []
    with wb_session(width=1500, height=1000, tag="r238") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        for name in PAGES:
            pg.goto(f"{BASE}/hud/{name}.html?token={token}", wait_until="domcontentloaded")
            pg.wait_for_timeout(900)
            st = pg.evaluate(PROBE)
            ok = (st.get("exists") and st.get("display") != "none" and st.get("w", 0) >= 150
                  and st.get("items", 0) >= 3)
            if not ok:
                bad_nav.append({name: st})
            if not all(st.get("hits") or [False]):
                bad_hit.append({name: st.get("hits")})
        say(not bad_nav, f"{len(PAGES)} 个页面左侧菜单都在（display/宽度/条目）", bad_nav)
        say(not bad_hit, "没有页面把导航压在内容下面", bad_hit)

        # 世界页：落地后菜单仍在
        pg.goto(f"{BASE}/hud/universe3d.html?enter=1&token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.__uni3d.ready === true", timeout=90000)
        pg.wait_for_timeout(8000)
        st = pg.evaluate(PROBE)
        surf = pg.evaluate("() => window.__uni3d.surface()")
        say(st.get("exists") and st.get("display") != "none" and st.get("w", 0) >= 150,
            "宇宙页落地后左侧菜单仍在", {"nav": st, "surface": surf.get("mode")})
        s.shot("a-universe-with-nav")

        # 不弹浏览器：邮件页点外链 → 工作台浮窗
        pg.goto(f"{BASE}/hud/mail.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_timeout(1200)
        before = len(pg.context.pages)
        link = pg.locator('a[href="https://mail.163.com"]').first
        if link.count() == 0:
            say(False, "邮件页上找不到 163 邮箱外链（判据无法执行）")
        else:
            link.click()
            pg.wait_for_timeout(1500)
            wbw = pg.evaluate("() => document.querySelectorAll('.wbw').length")
            after = len(pg.context.pages)
            say(wbw >= 1 and after == before,
                "点站外邮箱链接 → 工作台浮窗里开，浏览器没弹新窗口",
                {"wbw": wbw, "pages_before": before, "pages_after": after})
            s.shot("b-external-in-workbench")

        # 浮窗里的页面（iframe）点站外链接，也不能甩给浏览器 —— 要转交给父页面的 WBWin
        pg.evaluate("""() => {
          document.querySelectorAll('.wbw').forEach(e => e.remove());
          const f = document.createElement('iframe');
          f.id = 'fin'; f.src = '/hud/mail.html'; f.width = 700; f.height = 420;
          f.style.cssText = 'position:fixed;left:600px;top:120px;z-index:9999;border:1px solid #2f6bff';
          document.body.appendChild(f);
        }""")
        pg.wait_for_timeout(2500)
        n_before = pg.evaluate("() => document.querySelectorAll('.wbw').length")
        p_before = len(pg.context.pages)
        fr = pg.frame_locator("#fin").locator('a[href="https://mail.163.com"]').first
        if fr.count() == 0:
            say(False, "浮窗内找不到 163 外链（判据无法执行）")
        else:
            fr.click()
            pg.wait_for_timeout(1600)
            n_after = pg.evaluate("() => document.querySelectorAll('.wbw').length")
            p_after = len(pg.context.pages)
            say(n_after > n_before and p_after == p_before,
                "浮窗内点站外链接 → 仍然在工作台里开（父页出浮窗，浏览器不弹）",
                {"wbw": [n_before, n_after], "pages": [p_before, p_after]})
            s.shot("c-nested-external")

        say(not errs, "全程无 JS 报错", str(errs[:2]))

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "screenshots" / "r238-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
