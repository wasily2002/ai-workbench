# -*- coding: utf-8 -*-
"""R172 取证：对话式三维建模页。

验的是「一句话进去，模型出来，再一句话改」这条链：
A 首屏自动建一个餐桌（页面自带的引导）
B 再说「再高一点」→ 修订生效（模型 zf.s[1] 变大）
C 再说「换成木头的」→ 材质变化
D 换构件「画一个机器人，1.8 米高」
E 控制台无错误
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import BASE, login, wb_session   # noqa: E402

OUT = Path(r"D:\wbshots")
ERRS = []


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def ask(s, text, wait_ms=9000):
    s.js("""(() => { const q = document.getElementById('q');
        q.value = %s; document.getElementById('send').click(); return 1; })()""" % json.dumps(text))
    # 等“正在建模”消失
    try:
        s.page.wait_for_function(
            "() => { const m = document.querySelectorAll('.msg.a .b p');"
            " return ![...m].some(p => p.textContent.indexOf('正在建模') >= 0); }",
            timeout=wait_ms)
    except Exception:
        pass
    s.page.wait_for_timeout(1200)


def state(s):
    return J(s, """(() => {
      const t = (id) => (document.getElementById(id) || {}).textContent || '';
      return {name: t('m-name'), parts: t('m-parts'), bb: t('m-bb'), src: t('m-src'),
              stat: t('dock-stat'),
              msgs: [...document.querySelectorAll('.msg')].length,
              tris: (window.__m3d && 0) || 0};
    })()""")


with wb_session(width=1400, height=860, tag="r172") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.page.goto(BASE + "/hud/model3d.html", wait_until="domcontentloaded")
    s.js("localStorage.setItem('wb_token', %s)" % json.dumps(tok))
    s.page.goto(BASE + "/hud/model3d.html", wait_until="domcontentloaded")
    s.page.wait_for_function("() => !!document.getElementById('send')", timeout=20000)
    s.page.wait_for_timeout(2500)

    A = state(s)
    print("A 首屏", json.dumps(A, ensure_ascii=False), flush=True)
    s.shot("a-table")

    ask(s, "再高一点")
    B = state(s)
    print("B 加高", json.dumps(B, ensure_ascii=False), flush=True)
    s.shot("b-taller")

    ask(s, "换成金属的，改成蓝色")
    C = state(s)
    print("C 换材质", json.dumps(C, ensure_ascii=False), flush=True)
    s.shot("c-material")

    ask(s, "画一个 1.8 米高的机器人")
    D = state(s)
    print("D 机器人", json.dumps(D, ensure_ascii=False), flush=True)
    s.shot("d-robot")

    ask(s, "画一张 1.6 米长的原木餐桌")
    E = state(s)
    print("E 新构件", json.dumps(E, ensure_ascii=False), flush=True)
    # 侧 3/4 视角再拍一张，能看到腿与厚度
    s.js("""(() => { const c = document.getElementById('cv');
      c.dispatchEvent(new PointerEvent('pointerdown', {clientX: 900, clientY: 400, bubbles: true, pointerId: 1}));
      c.dispatchEvent(new PointerEvent('pointermove', {clientX: 1000, clientY: 360, bubbles: true, pointerId: 1}));
      c.dispatchEvent(new PointerEvent('pointerup', {clientX: 1000, clientY: 360, bubbles: true, pointerId: 1}));
      return 1; })()""")
    s.page.wait_for_timeout(900)
    s.shot("e-table")

    errs = [e for e in ERRS if "favicon" not in e.lower() and " 404" not in e]
    print("F 错误", json.dumps(errs[:6], ensure_ascii=False), flush=True)
    print("RESULT", json.dumps({"shots": ["a-table", "b-taller", "c-material", "d-robot", "e-table"],
                                "errs": len(errs), "A": A, "D": D}, ensure_ascii=False), flush=True)
