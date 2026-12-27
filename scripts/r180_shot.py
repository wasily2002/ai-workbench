# -*- coding: utf-8 -*-
"""R180 取证截图：内核面板（含视觉档）/ 反问候选 / 点了候选直接执行 / 看图（视觉档 + OCR 分工）。"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r180"
UP = os.path.expanduser(r"~/.ai-workbench/ai_uploads/0")
os.makedirs(UP, exist_ok=True)
DEMO = os.path.join(UP, "r180-demo.png")
src = r"D:\wasily-work\ai-workbench\docs\screenshots\r179-b-panel.png"
if os.path.exists(src):
    shutil.copyfile(src, DEMO)

tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('kernelBtn')", timeout_ms=30000)

    # 1) 开一个干净会话
    s.page.click("#newChat")
    time.sleep(1.2)

    # 2) 内核面板：视觉档卡片应该「可用」
    s.page.click("#kernelBtn")
    s.wait("() => document.getElementById('kpanel').classList.contains('on')")
    s.wait("() => /视觉档/.test(document.getElementById('kbody').textContent)", timeout_ms=25000)
    time.sleep(0.6)
    print("cards:", s.js("() => [...document.querySelectorAll('#kbody .kcard h4')].map(h=>h.textContent).join(' | ')"))
    print("vision card:", s.js("() => document.querySelectorAll('#kbody .kcard')[2].innerText.replace(/\\n/g,' / ')"))
    s.shot("a-kernel")
    s.page.keyboard.press("Escape")
    time.sleep(0.3)

    # 3) 说一句听不懂的话 → 反问候选（三个按钮）
    s.page.fill("#input", "这台机器今天表现怎么样啊哈哈")
    s.page.click("#send")
    s.wait("() => document.querySelector('.clarify') !== null", timeout_ms=120000)
    time.sleep(0.5)
    print("clarify buttons:", s.js("() => [...document.querySelectorAll('.clarify button')].map(b=>b.textContent).join(' | ')"))
    s.shot("b-clarify")

    # 4) 点第一个候选 → 直接执行
    s.page.click(".clarify button")
    s.wait("() => document.querySelectorAll('.msg.assistant .tool').length > 0", timeout_ms=120000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=120000)
    time.sleep(0.5)
    print("after pick:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop(); return t.innerText.replace(/\\n/g,' / ').slice(0,180); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("c-picked")

    # 5) 看图（视觉档）：带附件路径问「是什么界面」
    msg = "这张截图是什么界面？\n附件：r180-demo.png → " + DEMO
    s.page.fill("#input", msg)
    s.page.click("#send")
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=240000)
    time.sleep(0.8)
    print("vision reply:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop(); return t.innerText.replace(/\\n/g,' / ').slice(0,240); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.5)
    s.shot("d-vision")

print("RESULT SHOT-OK")
