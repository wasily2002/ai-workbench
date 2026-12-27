# -*- coding: utf-8 -*-
"""R188 截图：0 命中不再是空白——库里多少、可能想搜什么、怎么补，都在面板里。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r188"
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
    s.wait("() => { const b=document.querySelector('.need .pbody'); return b && !/读取中/.test(b.innerText); }",
           timeout_ms=30000)
    s.page.click(".need .pmode")
    time.sleep(0.8)

    s.page.fill(".need .pq", "饕餮魑魅魍魉")
    # 等「这一轮请求真的回来了」：面包屑里带上本词才算渲染完成（旧的空 q 结果不算）
    s.wait("() => { const c=document.querySelector('.need .pcrumb');"
           " return c && c.innerText.indexOf('饕餮') >= 0; }", timeout_ms=30000)
    time.sleep(0.6)
    print("crumb:", s.js("() => document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("body:", s.js("() => document.querySelector('.need .pbody').innerText.replace(/\\n/g,' / ')")[:300])
    print("empty:", s.js("() => document.querySelector('.need .pempty').innerText.replace(/\\n/g,' / ')"))
    print("chips:", s.js("() => [...document.querySelectorAll('.need .psw')].map(x=>x.innerText).join(' / ')"))
    s.shot("a-empty")

    # 点第一个建议词：词一换，结果就该出来
    s.page.click(".need .psw")
    s.wait("() => { const b=document.querySelector('.need .pbody');"
           " return b && !!b.querySelector('.pi[data-i]') && !/读取中/.test(b.innerText); }",
           timeout_ms=30000)
    time.sleep(0.6)
    print("after chip:",
          s.js("() => document.querySelector('.need .pq').value + ' | '"
               " + document.querySelector('.need .pcrumb').innerText.replace(/\\n/g,' / ')"))
    print("rows:", s.js("() => [...document.querySelectorAll('.need .pi[data-i]')].length"))
    s.shot("b-suggest")

print("RESULT SHOT-OK")
