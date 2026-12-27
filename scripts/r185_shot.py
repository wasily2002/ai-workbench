# -*- coding: utf-8 -*-
"""R185 取证截图：底条带「全部加载」→ 一次点完 183 条。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r185"
STABLE = ("() => { const b=document.querySelector('.need .pbody');"
          " return b && b.querySelector('.pi[data-i]') && !/读取中/.test(b.innerText); }")

tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('newChat')", timeout_ms=30000)
    s.page.click("#newChat")
    time.sleep(1.2)

    s.page.fill("#input", "看看文件")
    s.page.click("#send")
    s.wait("() => document.querySelector('.need') !== null", timeout_ms=120000)
    time.sleep(0.4)

    s.page.click(".need [data-pick]")
    s.wait(STABLE, timeout_ms=30000)
    time.sleep(0.4)
    for _ in range(3):
        s.page.click(".need .pbody .pi.dir")
        s.wait(STABLE, timeout_ms=30000)
        time.sleep(0.5)

    print("crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("rows:", s.js("() => document.querySelectorAll('.need .pbody .pi[data-i]').length"))
    print("more bar:", s.js("() => { const m=document.querySelector('.need .pi.more'); return m ? m.innerText.replace(/\\n/g,' / ') : ''; }"))
    print("has 全部加载:", s.js("() => !!document.querySelector('.need .pi.more .pall')"))
    s.shot("a-all-btn")

    # 点「全部加载」（不是整条底栏）
    s.page.click(".need .pi.more .pall")
    s.wait("() => { const b=document.querySelector('.need .pbody');"
           " return b && document.querySelectorAll('.need .pbody .pi[data-i]').length > 150; }",
           timeout_ms=30000)
    time.sleep(0.5)
    print("rows after all:", s.js("() => document.querySelectorAll('.need .pbody .pi[data-i]').length"))
    print("more gone:", s.js("() => document.querySelector('.need .pi.more') === null"))
    s.js("() => { const l=document.querySelector('.need .plist'); l.scrollTop = l.scrollHeight; }")
    time.sleep(0.4)
    s.shot("b-all-loaded")

print("RESULT SHOT-OK")
