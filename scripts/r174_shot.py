# -*- coding: utf-8 -*-
"""R174 取证：左侧菜单 / 首页 / 设置 / 收件箱 / 世界主页屏 / 可拖浮窗 / 豆包式输入框。

    $env:WB_BASE='http://127.0.0.1:8013'
    & .venv\\Scripts\\python.exe scripts\\r174_shot.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session  # noqa: E402

print("BASE =", BASE)
TA = "#ask textarea"

with wb_session(width=1440, height=900, tag="r174") as s:
    p = s.page
    bad = []
    p.on("response", lambda r: bad.append(f"{r.status} {r.url}") if r.status >= 400 else None)

    # 1. 根路径 = 首页
    p.goto(BASE + "/", wait_until="load")
    p.wait_for_timeout(2200)
    print("root title:", p.title())
    print("nav:", p.evaluate(
        "() => Array.from(document.querySelectorAll('#hudNav .item span')).map(x => x.textContent)"))
    print("status:", p.evaluate(
        "() => Array.from(document.querySelectorAll('#wbStatus .st')).map(x => x.dataset.p)"))
    print("composer:", p.evaluate("() => !!document.querySelector('#ask textarea')"))
    print("docked card:", p.evaluate("() => (document.getElementById('docked')||{}).textContent.trim().slice(0,40)"))
    s.shot("a-home")

    # 2. 设置
    p.goto(BASE + "/hud/settings.html", wait_until="load")
    p.wait_for_timeout(1800)
    print("seg:", p.evaluate(
        "() => Array.from(document.querySelectorAll('#seg button')).map(b => b.dataset.m + (b.classList.contains('on') ? '*' : ''))"))
    print("engine:", p.evaluate("() => document.getElementById('ePill').textContent"))
    s.shot("b-settings")

    # 3. 收件箱
    p.goto(BASE + "/hud/inbox.html", wait_until="load")
    p.wait_for_timeout(1600)
    print("inbox:", p.evaluate("() => document.getElementById('cnt').textContent"))
    s.shot("c-inbox")

    # 4. 世界 + 主页屏 + 可拖浮窗
    try:
        p.goto(BASE + "/hud/universe3d.html?enter=1", wait_until="load")
        p.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=90000)
        p.wait_for_timeout(10000)
        print("world canvases:", p.evaluate("() => document.querySelectorAll('canvas').length"))
        print("win api:", p.evaluate("() => typeof window.WBWin"))
        s.shot("d-world")
        p.evaluate("() => window.WBWin.open({title:'工作台主页', url:'https://wasily2002.github.io/ai-workbench/', w:620, h:420})")
        p.wait_for_timeout(2500)
        s.shot("e-window")
        # 放进工作台
        p.click(".wbw .dock")
        p.wait_for_timeout(500)
        print("docked after click:", p.evaluate("() => localStorage.getItem('wb_docked')"))
        s.shot("f-dock")
    except Exception as e:
        print("world fail:", type(e).__name__, e)

    # 5. 回首页看卡片 + 输入框弹层 + 真发一句
    p.goto(BASE + "/", wait_until="load")
    p.wait_for_timeout(1500)
    print("docked now:", p.evaluate("() => (document.getElementById('docked')||{}).textContent.trim().slice(0,40)"))
    s.shot("g-home-docked")
    try:
        p.wait_for_selector(TA, timeout=15000)
        p.click(TA)
        p.type(TA, "/")
        p.wait_for_timeout(500)
        print("slash:", p.evaluate(
            "() => Array.from(document.querySelectorAll('#ask .pop .it b')).map(x => x.textContent)"))
        s.shot("h-slash")
        p.keyboard.press("Escape")
        p.fill(TA, "")
        p.type(TA, "@")
        p.wait_for_timeout(500)
        print("at:", p.evaluate(
            "() => Array.from(document.querySelectorAll('#ask .pop .it b')).map(x => x.textContent)"))
        s.shot("i-at")
        p.keyboard.press("Escape")
        p.fill(TA, "用一句话说明你能做什么")
        p.click("#ask .send")
        p.wait_for_function("() => !!document.querySelector('#thread .m.a')", timeout=150000)
        p.wait_for_timeout(9000)
        print("reply:", p.evaluate(
            "() => { const a = document.querySelector('#thread .m.a'); return a ? a.textContent.slice(0, 220) : '' }"))
        s.shot("j-reply")
    except Exception as e:
        print("composer fail:", type(e).__name__, e)

    print("http>=400:", bad[:12])
    print("done")
