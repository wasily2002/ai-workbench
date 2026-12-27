# -*- coding: utf-8 -*-
"""R181 取证截图：反问候选带「点了要填什么」→ 点开表单 → 填完才真执行。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r181"
tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('newChat')", timeout_ms=30000)
    s.page.click("#newChat")
    time.sleep(1.2)

    # 1) 一句听不懂的话 → 三个候选（其中「在本机工作台的文件里检索」缺关键词）
    s.page.fill("#input", "这台机器今天表现怎么样啊哈哈")
    s.page.click("#send")
    s.wait("() => document.querySelector('.clarify') !== null", timeout_ms=180000)
    time.sleep(0.5)
    print("candidates:", s.js("() => [...document.querySelectorAll('.clarify button')].map(b=>b.textContent).join(' | ')"))
    print("missing flags:", s.js("() => (window.__c||1) && [...document.querySelectorAll('.clarify button')].length"))
    s.shot("a-clarify")

    # 2) 点「在本机工作台的文件里检索」→ 应该摊开缺参数表单，而不是空跑
    btns = s.js("() => [...document.querySelectorAll('.clarify button')].map(b=>b.textContent)")
    idx = next((i for i, t in enumerate(btns or []) if "检索" in t), 1)
    s.page.click(f".clarify button:nth-of-type({int(idx) + 1})")
    s.wait("() => document.querySelector('.need') !== null", timeout_ms=30000)
    time.sleep(0.4)
    print("need card:", s.js("() => document.querySelector('.need').innerText.replace(/\\n/g,' / ')"))
    print("tool cards so far:", s.js("() => document.querySelectorAll('.msg.assistant .tool').length"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("b-need-form")

    # 3) 填关键词 → 执行 → 这次真跑
    s.page.fill(".need input", "规则")
    s.page.click(".need [data-run]")
    s.wait("() => document.querySelectorAll('.msg.assistant .tool').length > 0", timeout_ms=60000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=60000)
    time.sleep(0.6)
    print("after run:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop(); return t.innerText.replace(/\\n/g,' / ').slice(0,220); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("c-need-run")

print("RESULT SHOT-OK")
