# -*- coding: utf-8 -*-
"""R182 取证截图：缺参数表单里的「最近」挑选器（只给文本文件）→ 选中 → 真读。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r182"
tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('newChat')", timeout_ms=30000)
    s.page.click("#newChat")
    time.sleep(1.2)

    # 1) 「看看文件」→ 说明清楚缺 path，表单里带「最近」
    s.page.fill("#input", "看看文件")
    s.page.click("#send")
    s.wait("() => document.querySelector('.need') !== null", timeout_ms=120000)
    time.sleep(0.5)
    print("need:", s.js("() => document.querySelector('.need').innerText.replace(/\\n/g,' / ')"))
    print("pick button:", s.js("() => !!document.querySelector('.need [data-pick]')"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("a-need")

    # 2) 点「最近」→ 候选列表（want=text，只给文本文件）
    s.page.click(".need [data-pick]")
    s.wait("() => { const l=document.querySelector('.need .plist'); return l && !l.hidden && l.querySelector('.pi[data-i]'); }",
           timeout_ms=30000)
    time.sleep(0.4)
    print("candidates:", s.js("() => [...document.querySelectorAll('.need .plist .pi[data-i]')].slice(0,5).map(r=>r.innerText.replace(/\\n/g,' / ')).join(' || ')"))
    s.shot("b-pick")

    # 3) 选第一条 → 填入 → 执行
    s.page.click(".need .plist .pi[data-i='0']")
    time.sleep(0.3)
    print("filled:", s.js("() => document.querySelector('.need input[data-k=path]').value"))
    s.page.click(".need [data-run]")
    s.wait("() => document.querySelectorAll('.msg.assistant .tool').length > 0", timeout_ms=120000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=120000)
    time.sleep(0.6)
    print("after run:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop(); return t.innerText.replace(/\\n/g,' / ').slice(0,240); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("c-read")

print("RESULT SHOT-OK")
