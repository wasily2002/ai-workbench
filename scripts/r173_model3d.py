# -*- coding: utf-8 -*-
"""R173 取证：AI 链路是否真的接上了 + 语义/形体收口。

验六件事：
A 首屏：引擎徽标要如实写出「规则 + 本机 AI（已就绪）」，不是写死一个"就绪"
B 规则直出：「一个日式矮茶几」→ table，且高度被压到 0.56（"矮"是尺寸语义）
C 智能兜底：「一个北欧风的边几」→ 规则认不出（block），本机 1.5B 给出 table
D 断链旧账：「放个超大的圆形花盆」→ 超大要放大，但模型乱给的 10 米要被丢掉
E 机器人：肩板收窄、上下臂对齐、补了肩/肘/膝关节
F 控制台无错误
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
import urllib.request   # noqa: E402
from scripts.wb_shot import BASE, login, wb_session   # noqa: E402

OUT = Path(r"D:\wbshots")
ERRS = []


def api(path, payload=None, tok=""):
    url = BASE + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", "Bearer " + (tok or ""))
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def ask(s, text, wait_ms=40000):
    s.js("""(() => { const q = document.getElementById('q');
        q.value = %s; document.getElementById('send').click(); return 1; })()""" % json.dumps(text))
    try:
        s.page.wait_for_function(
            "() => { const m = document.querySelectorAll('.msg.a .b p');"
            " return ![...m].some(p => p.textContent.indexOf('正在建模') >= 0); }",
            timeout=wait_ms)
    except Exception:
        pass
    s.page.wait_for_timeout(1000)


def state(s):
    return J(s, """(() => {
      const t = (id) => (document.getElementById(id) || {}).textContent || '';
      const last = [...document.querySelectorAll('.msg.a .m')].pop();
      return {name: t('m-name'), parts: t('m-parts'), bb: t('m-bb'), src: t('m-src'),
              stat: t('dock-stat'), engine: t('engine'),
              meta: last ? last.textContent : ''};
    })()""")


with wb_session(width=1400, height=860, tag="r173") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.page.goto(BASE + "/hud/model3d.html", wait_until="domcontentloaded")
    s.js("localStorage.setItem('wb_token', %s)" % json.dumps(tok))
    s.page.goto(BASE + "/hud/model3d.html", wait_until="domcontentloaded")
    s.page.wait_for_function("() => !!document.getElementById('send')", timeout=20000)
    s.page.wait_for_timeout(2500)

    eng = api("/api/model3d/engine", tok=tok)
    print("E0 引擎", json.dumps({k: eng.get(k) for k in
                                ("usable", "runtime", "model", "models", "loaded", "error")},
                               ensure_ascii=False), flush=True)

    A = state(s)
    print("A 首屏", json.dumps(A, ensure_ascii=False), flush=True)
    s.shot("a-boot")

    # ---- B 规则直出（0 延迟，不该问模型）
    t0 = time.time()
    rB = api("/api/model3d/compose", {"prompt": "一个日式矮茶几", "llm": True, "timeout": 30}, tok)
    print("B 矮茶几 %.1fs src=%s bb=%s llm=%s" % (time.time() - t0, rB.get("source"),
          json.dumps(rB.get("bb"), ensure_ascii=False), json.dumps(rB.get("llm"), ensure_ascii=False)), flush=True)
    ask(s, "一个日式矮茶几")
    s.shot("b-tea")

    # ---- C 智能兜底：手里已经有模型时说一个词表里没有的新对象
    t0 = time.time()
    rC = api("/api/model3d/compose", {"prompt": "来一个接待台", "llm": True, "timeout": 30}, tok)
    print("C 接待台(带模型) %.1fs src=%s kind=%s llm=%s" % (time.time() - t0, rC.get("source"),
          (rC.get("model") or {}).get("kind"), json.dumps(rC.get("llm"), ensure_ascii=False)), flush=True)
    ask(s, "来一个接待台")
    s.shot("c-llm")

    # ---- D 超大 + 离谱数字
    rD = api("/api/model3d/compose", {"prompt": "放个超大的圆形花盆", "llm": False}, tok)
    print("D 花盆 src=%s bb=%s" % (rD.get("source"), json.dumps(rD.get("bb"), ensure_ascii=False)), flush=True)

    # ---- E 机器人
    ask(s, "画一个 1.8 米高的机器人")
    E = state(s)
    print("E 机器人", json.dumps(E, ensure_ascii=False), flush=True)
    s.shot("e-robot")

    # ---- F 木桌 + 修订
    ask(s, "画一张 1.6 米长的原木餐桌")
    s.js("""(() => { const c = document.getElementById('cv');
      c.dispatchEvent(new PointerEvent('pointerdown', {clientX: 900, clientY: 400, bubbles: true, pointerId: 1}));
      c.dispatchEvent(new PointerEvent('pointermove', {clientX: 1010, clientY: 355, bubbles: true, pointerId: 1}));
      c.dispatchEvent(new PointerEvent('pointerup', {clientX: 1010, clientY: 355, bubbles: true, pointerId: 1}));
      return 1; })()""")
    s.page.wait_for_timeout(900)
    s.shot("f-wood")

    errs = [e for e in ERRS if "favicon" not in e.lower() and " 404" not in e]
    print("G 错误", json.dumps(errs[:6], ensure_ascii=False), flush=True)
    print("RESULT", json.dumps({"shots": ["a-boot", "b-tea", "c-llm", "e-robot", "f-wood"],
                                "errs": len(errs), "engine": eng.get("usable"),
                                "b_src": rB.get("source"), "c_src": rC.get("source"),
                                "A": A, "E": E}, ensure_ascii=False), flush=True)
