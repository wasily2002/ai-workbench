# -*- coding: utf-8 -*-
"""R179 取证：内核面板（状态 / 路由自检 / 版本）。

只读 + 两次路由自检，不跑迭代（迭代已在 r179_iterate.py 实测并落库 v1）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r179"
tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    s.page.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => !!document.getElementById('kernelBtn')", timeout_ms=30000)
    time.sleep(0.6)
    s.shot("a-entry")          # 顶栏多了一个「内核」

    s.page.click("#kernelBtn")
    s.wait("() => document.getElementById('kpanel').classList.contains('on')")
    s.wait("() => /角色分工/.test(document.getElementById('kbody').textContent)", timeout_ms=25000)

    # 先跑一次路由自检：让内核真的动一次，预算/驻留才有数（进程重启后是 0）
    s.js("() => { document.getElementById('kq').value = '还有哪些代码没提交'; }")
    s.page.click("#kRoute")
    s.wait("() => /派给|失败/.test(document.getElementById('kRouteOut').textContent)", timeout_ms=120000)
    print("route1:", s.js("() => document.getElementById('kRouteOut').innerText.replace(/\\n/g,' / ')"))

    # 关掉再开：让 status 重新拉一遍（此时已有调用记录）
    s.page.click("#kX")
    time.sleep(0.4)
    s.page.click("#kernelBtn")
    s.wait("() => /角色分工/.test(document.getElementById('kbody').textContent)", timeout_ms=25000)
    time.sleep(0.6)
    print("budget:", s.js("() => document.querySelectorAll('#kbody .kcard')[2].innerText.replace(/\\n/g,' / ')"))
    print("keepalive:", s.js("() => document.querySelectorAll('#kbody .kcard')[1].innerText.replace(/\\n/g,' / ')"))
    s.shot("b-panel")

    # 胡话 → 应该反问，而不是乱调技能
    s.js("() => { document.getElementById('kq').value = '这台机器今天表现怎么样啊哈哈'; }")
    s.page.click("#kRoute")
    s.wait("() => /派给|失败/.test(document.getElementById('kRouteOut').textContent)", timeout_ms=120000)
    time.sleep(0.3)
    print("route2:", s.js("() => document.getElementById('kRouteOut').innerText.replace(/\\n/g,' / ')"))
    s.js("() => { const b=document.getElementById('kbody'); b.scrollTop = b.scrollHeight; }")
    time.sleep(0.4)
    s.shot("c-route")

    # 版本列表
    s.page.click("#kVers")
    s.wait("() => /v\\d|还没有版本/.test(document.getElementById('kIterOut').textContent)", timeout_ms=20000)
    print("vers:", s.js("() => document.getElementById('kIterOut').innerText.replace(/\\n/g,' / ')"))
    time.sleep(0.3)
    s.shot("d-iter")

print("RESULT SHOT-OK")
