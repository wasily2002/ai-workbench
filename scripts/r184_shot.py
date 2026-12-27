# -*- coding: utf-8 -*-
"""R184 取证截图：大目录「还有 N 项」+ 点加载更多后按钮消失；时间列给日期。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r184"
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

    # 最近 → 打开工作区 → ai-workbench → app
    s.page.click(".need [data-pick]")
    s.wait(STABLE, timeout_ms=30000)
    time.sleep(0.4)
    for step in range(3):
        s.page.click(".need .pbody .pi.dir")
        s.wait(STABLE, timeout_ms=30000)
        time.sleep(0.6)
        print(f"crumb{step}:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))

    rows = s.js("() => document.querySelectorAll('.need .pbody .pi[data-i]').length")
    more = s.js("() => { const m=document.querySelector('.need .pi.more'); return m ? m.innerText.replace(/\\n/g,' / ') : ''; }")
    dates = s.js("() => [...document.querySelectorAll('.need .pbody .pi[data-i] span')].map(x=>x.innerText).filter(t=>/ · /.test(t)).slice(0,4)")
    print("rows:", rows, "| more:", more)
    print("sub samples:", dates)
    print("more visible without scrolling:", s.js(
        "() => { const m=document.querySelector('.need .pi.more'); if(!m) return false;"
        " const l=document.querySelector('.need .plist').getBoundingClientRect();"
        " const r=m.getBoundingClientRect(); return r.top < l.bottom - 4 && r.bottom <= l.bottom + 4; }"))
    s.shot("a-more")

    # 点「还有 N 项」→ 追加，按钮应消失
    s.page.click(".need .pi.more")
    s.wait("() => !document.querySelector('.need .pi.more')", timeout_ms=30000)
    time.sleep(0.5)
    print("after click rows:", s.js("() => document.querySelectorAll('.need .pbody .pi[data-i]').length"))
    print("more gone:", s.js("() => document.querySelector('.need .pi.more') === null"))
    s.js("() => { const l=document.querySelector('.need .plist'); l.scrollTop = l.scrollHeight; }")
    time.sleep(0.4)
    s.shot("b-loaded")

    # 顺手验：搜索时旧响应不覆盖（快速改两次关键词，最终结果应对应当前关键词）
    s.page.fill(".need .pq", "ai_copilot")
    time.sleep(0.12)
    s.page.fill(".need .pq", "kernel")
    time.sleep(1.0)
    s.wait("() => { const b=document.querySelector('.need .pbody');"
           " return b && /kernel/i.test(b.innerText) && !/读取中/.test(b.innerText); }",
           timeout_ms=30000)
    time.sleep(0.5)
    names = s.js("() => [...document.querySelectorAll('.need .pbody .pi[data-i] b')].map(x=>x.innerText.trim())")
    print("final search rows:", names)
    print("all kernel:", all("kernel" in n for n in names) if names else False)
    s.shot("c-search")

print("RESULT SHOT-OK")
