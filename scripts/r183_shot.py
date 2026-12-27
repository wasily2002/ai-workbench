# -*- coding: utf-8 -*-
"""R183 取证截图：路径浏览器——最近 → 打开工作区 → 进目录 → 搜索 → 选中执行。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r183"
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

    # 1) 最近面板：面包屑 + 搜索框 + 「打开工作区」
    s.page.click(".need [data-pick]")
    s.wait("() => { const b=document.querySelector('.need .pbody'); return b && b.querySelector('.pi'); }",
           timeout_ms=30000)
    time.sleep(0.5)
    print("crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("has search:", s.js("() => !!document.querySelector('.need .pq')"))
    print("first rows:", s.js("() => [...document.querySelectorAll('.need .pbody .pi')].slice(0,4).map(r=>r.innerText.replace(/\\n/g,' / ')).join(' || ')"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.3)
    s.shot("a-recent")

    # 2) 点「打开工作区」→ 进目录，面包屑 + 上一级
    s.page.click(".need .pbody .pi.dir")
    s.wait("() => { const c=document.querySelector('.need .pcrumb'); return c && /↑|已到根/.test(c.innerText); }",
           timeout_ms=30000)
    time.sleep(0.5)
    print("dir crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    s.shot("b-dir")

    # 3) 进 ai-workbench 子目录，再在搜索框里搜 ai_copilot
    STABLE = "() => { const b=document.querySelector('.need .pbody'); return b && b.querySelector('.pi[data-i]') && !/读取中/.test(b.innerText); }"
    s.page.click(".need .pbody .pi.dir")
    s.wait(STABLE, timeout_ms=30000)
    time.sleep(0.6)
    print("walk crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    s.page.click(".need .pbody .pi.dir")
    s.wait(STABLE, timeout_ms=30000)
    time.sleep(0.6)
    s.page.fill(".need .pq", "ai_copilot")
    s.wait(STABLE, timeout_ms=30000)
    time.sleep(0.8)
    s.wait(STABLE, timeout_ms=30000)
    print("search crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("search rows:", s.js("() => [...document.querySelectorAll('.need .pbody .pi')].map(r=>r.innerText.replace(/\\n/g,' / ')).join(' || ')"))
    s.shot("c-search")

    # 4) 选中 ai_copilot.py → 填入 → 执行
    s.page.click(".need .pbody .pi[data-i='0']")
    time.sleep(0.4)
    print("filled:", s.js("() => document.querySelector('.need input[data-k=path]').value"))
    print("panel closed:", s.js("() => document.querySelector('.need .plist').hidden"))
    s.page.click(".need [data-run]")
    s.wait("() => document.querySelectorAll('.msg.assistant .tool').length > 0", timeout_ms=120000)
    s.wait("() => !document.querySelector('.msg.assistant.busy')", timeout_ms=180000)
    time.sleep(0.6)
    print("after run:", s.js("() => { const t=[...document.querySelectorAll('.msg.assistant')].pop(); return t.innerText.replace(/\\n/g,' / ').slice(0,240); }"))
    s.js("() => { const st=document.getElementById('stream'); st.scrollTop = st.scrollHeight; }")
    time.sleep(0.4)
    s.shot("d-read")

print("RESULT SHOT-OK")
