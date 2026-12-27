# -*- coding: utf-8 -*-
"""R186 取证截图：路径选择器切「内容」→ 搜「规则」→ 命中文件库副本 → 选中执行读出正文。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r186"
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

    # 打开选择器 → 切到「内容」模式
    s.page.click(".need [data-pick]")
    s.wait("() => { const b=document.querySelector('.need .pbody'); return b && !/读取中/.test(b.innerText); }",
           timeout_ms=30000)
    print("mode btn before:", s.js("() => { const m=document.querySelector('.need .pmode');"
                                   " return m ? m.textContent + '/' + m.dataset.mode : 'missing'; }"))
    s.page.click(".need .pmode")
    time.sleep(0.8)
    print("mode btn after:", s.js("() => { const m=document.querySelector('.need .pmode');"
                                  " return m.textContent + '/' + m.dataset.mode; }"))

    # 搜「规则」
    s.page.fill(".need .pq", "规则")
    s.wait("() => { const b=document.querySelector('.need .pbody');"
           " return b && !!b.querySelector('.pi[data-i]') && !/读取中/.test(b.innerText); }",
           timeout_ms=30000)
    time.sleep(0.6)
    print("crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("rows:", s.js("() => [...document.querySelectorAll('.need .pbody .pi[data-i]')].map(r=>r.innerText.replace(/\\n/g,' / ')).join(' || ')"))
    s.shot("a-content")

    # 选中 → 填入 → 执行
    s.page.click(".need .pbody .pi[data-i='0']")
    time.sleep(0.3)
    print("filled:", s.js("() => document.querySelector('.need input[data-k=path]').value"))
    s.page.click(".need [data-run]")
    s.wait("() => document.querySelectorAll('.msg.assistant .tool').length > 0", timeout_ms=120000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=180000)
    time.sleep(0.6)
    print("after run:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop();"
                             " return t.innerText.replace(/\\n/g,' / ').slice(0,260); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("b-read")

print("RESULT SHOT-OK")
