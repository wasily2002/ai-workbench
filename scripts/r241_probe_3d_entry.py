# -*- coding: utf-8 -*-
r"""R241 取证：点「进入 3D 世界」（以及「我的世界」菜单）不再弹浏览器窗口，世界在工作台里开。

用户原话：「点击进入三维世界不要弹出浏览器窗口」。

判据（逐个入口）：
  A) context.pages 数量不变（不新开标签/窗口），且 window.open 未被调用
  B) 页面自己没被顶掉（location.pathname 仍是入口页）
  C) 出现工作台浮层 `.wbw`，其 iframe 的 src 是 universe3d，且左侧站导航仍可见、没被浮层压住
  D) 浮层里的世界真的跑起来了（iframe 内 `window.__uni3d` 存在）
  E) 全程无 JS 报错
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8041"
OUT, ok_all = [], True

ENTRIES = [
    ("home.html「进入 3D 世界」", "/hud/home.html", "a.btn.primary[data-wb3d]"),
    # R263：驾驶舱页（/hud/index.html）已删，原来那条入口探针改为迁到首页的图书馆卡片
    ("home.html 图书馆", "/hud/home.html", "a.btn[href*='world.html']"),
    ("左侧导航「我的世界」", "/hud/home.html", "#hudNav a.item[data-wb3d]"),
]


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


PROBE = """() => {
  window.__opens = [];
  const o = window.open;
  window.open = function(u) { window.__opens.push(String(u)); return o.apply(window, arguments); };
  return true;
}"""

STATE = """() => {
  const w = document.querySelector('.wbw');
  const ifr = w ? w.querySelector('iframe') : null;
  const nav = document.getElementById('hudNav');
  const nr = nav ? nav.getBoundingClientRect() : null;
  const wr = w ? w.getBoundingClientRect() : null;
  return {
    wins: document.querySelectorAll('.wbw').length,
    src: ifr ? (ifr.getAttribute('src') || '') : '',
    navW: nr ? Math.round(nr.width) : 0,
    // 浮层左沿必须在导航右侧之外（208 + 8），不能盖住菜单
    gap: (nr && wr) ? Math.round(wr.left - nr.right) : -1,
    navVisible: !!(nav && getComputedStyle(nav).display !== 'none'),
    path: location.pathname,
    opens: (window.__opens || []).length,
    frameUni: (() => { try { const f = ifr.contentWindow; return !!(f && f.__uni3d); }
                      catch (e) { return 'blocked'; } })(),
  };
}"""


def main():
    from wb_shot import wb_session
    with wb_session(width=1500, height=960, tag="r241") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        for i, (name, path, sel) in enumerate(ENTRIES):
            s.page.goto(BASE + path, wait_until="networkidle")
            s.page.wait_for_timeout(900)
            before = len(s.context.pages)
            path0 = s.page.url
            s.page.evaluate(PROBE)
            el = s.page.query_selector(sel)
            if not el:
                say(False, f"{name}：入口存在", sel)
                continue
            el.click()
            s.page.wait_for_timeout(2600)
            st = s.page.evaluate(STATE)
            after = len(s.context.pages)
            say(after == before, f"{name}：没开新浏览器页面", f"{before}->{after}")
            say(st["opens"] == 0, f"{name}：没走 window.open", st["opens"])
            say(st["path"] == path.split("?")[0], f"{name}：自己这页没被顶掉", f"{path0} -> {st['path']}")
            say(st["wins"] == 1 and "universe3d.html" in st["src"],
                f"{name}：工作台里出浮层装的是世界", f"wins={st['wins']} src={st['src']}")
            say(st["navVisible"] and st["navW"] >= 150 and st["gap"] >= 0,
                f"{name}：左侧导航仍在且没被浮层压住", f"navW={st['navW']} gap={st['gap']}")
            if i == 0:
                # 世界要真的跑起来（WebGL 初始化 + __uni3d 导出），最多等 60 s
                s.page.wait_for_timeout(3000)
                try:
                    s.page.wait_for_function(
                        "() => { const f = document.querySelector('.wbw iframe');"
                        " try { return !!(f && f.contentWindow && f.contentWindow.__uni3d); }"
                        " catch (e) { return false; } }", timeout=60000)
                    booted = True
                except Exception:
                    booted = False
                say(booted, "浮层里的世界真的跑起来了（__uni3d 在）")
                s.shot("a-world-in-shell")
                # 关掉浮层回到原页（3D 还在跑时 CPU 忙，等久一点）
                s.page.evaluate("() => document.querySelector(\".wbw .h [data-a='close']\").click()")
                s.page.wait_for_timeout(1800)
                bak = s.page.evaluate("() => ({wins: document.querySelectorAll('.wbw').length,"
                                      " path: location.pathname})")
                say(bak["wins"] == 0 and bak["path"] == "/hud/home.html",
                    "Esc/× 关掉世界后回到原页面", bak)
                s.shot("b-back-to-home")
        say(not errs, "无 JS 报错", errs[:2])

    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "SOME FAIL")
    (ROOT / "docs" / "screenshots" / "r241-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "SOME FAIL") + "\n", encoding="utf-8")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
