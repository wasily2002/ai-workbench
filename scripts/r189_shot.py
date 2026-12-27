# -*- coding: utf-8 -*-
"""R189 截图：副驾里一句话建模 → 卡片里的「打开三维视图」→ 自绘窗体里真的出模型。

探测一律走 frame_locator：page.frames 里取到的 Frame 对象在 iframe 换地址后会滞后，
拿它读 DOM 会读到旧的那份（本轮就因此把「已建好」误判成空白 60 秒）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r189"
BRIEF = "做一个 600×400×10 的铝板，四角各一个孔"
tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('newChat')", timeout_ms=30000)
    s.page.click("#newChat")
    time.sleep(1.2)

    s.page.fill("#input", BRIEF)
    s.page.click("#send")
    s.wait("() => !!document.querySelector('.msg.assistant .tool')", timeout_ms=120000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=120000)
    time.sleep(0.6)
    s.js("() => { const h=document.querySelector('.msg.assistant .tool'); "
         " if (h && !h.classList.contains('open')) h.querySelector('.th').click(); }")
    time.sleep(0.5)
    print("plan:", s.js("() => { const m=[...document.querySelectorAll('.msg.assistant .meta')].pop();"
                        " return m ? m.innerText.replace(/\\n/g,' / ') : ''; }"))
    print("tool:", s.js("() => { const t=document.querySelector('.msg.assistant .tool');"
                        " return t ? t.innerText.replace(/\\n/g,' / ').slice(0,200) : ''; }"))
    s.shot("a-build")

    s.page.click("[data-mdl]")
    s.wait("() => { const f=document.querySelector('.mdlwin'); "
           " return f && getComputedStyle(f).display !== 'none'; }", timeout_ms=20000)
    fl = s.page.frame_locator(".mdlwin .mf")
    ready, tries, log = False, 0, ""
    while tries < 40:
        time.sleep(1)
        tries += 1
        try:
            log = fl.locator("#log").inner_text(timeout=2000)
        except Exception:
            continue
        if "已建" in log:
            ready = True
            break
    print("ready:", ready, "after", tries, "s")
    print("log:", log.replace("\n", " / ")[:220])
    print("title:", s.js("() => { const b=document.querySelector('.mdlwin .mb b');"
                         " if (!b) return 'no b'; const r=b.getBoundingClientRect();"
                         " const cs=getComputedStyle(b);"
                         " return {t: b.innerText, rect:[Math.round(r.x),Math.round(r.y),"
                         " Math.round(r.width),Math.round(r.height)], c:cs.color, fs:cs.fontSize,"
                         " d:cs.display, v:cs.visibility, o:cs.opacity}; }"))
    try:
        print("hud:", fl.locator("#hud").inner_text(timeout=2000).replace("\n", " / ")[:160])
    except Exception as e:
        print("hud probe:", e)
    try:
        print("canvas:", fl.locator("#right canvas").evaluate(
            "c => [c.width, c.height]", timeout=2000))
    except Exception as e:
        print("canvas probe:", e)
    time.sleep(1.2)
    s.shot("b-3d")

print("RESULT SHOT-OK")
