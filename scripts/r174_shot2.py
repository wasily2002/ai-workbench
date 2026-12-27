# -*- coding: utf-8 -*-
"""R174 收口取证：主页默认改为本机工作台后，首页 / 设置 / 世界三张图。"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session

with wb_session(width=1440, height=900, tag="r174") as s:
    p = s.page
    p.goto(BASE + "/hud/site.html", wait_until="load")
    p.wait_for_timeout(1600)
    print("site title:", p.title())
    print("engine:", p.evaluate("() => document.getElementById('kEngine').textContent"))
    s.shot("m-site")

    p.goto(BASE + "/", wait_until="load")
    p.wait_for_timeout(2500)
    print("site mode:", p.evaluate(
        "() => fetch('/api/site/home').then(r=>r.json()).then(d=>d.mode + ' ' + d.url)"))
    p.wait_for_function("() => !!document.querySelector('#siteFrame').src", timeout=8000)
    p.wait_for_timeout(1500)
    print("frame src:", p.evaluate("() => document.getElementById('siteFrame').src"))
    s.shot("a-home")

    p.goto(BASE + "/hud/settings.html", wait_until="load")
    p.wait_for_timeout(1800)
    print("seg:", p.evaluate(
        "() => Array.from(document.querySelectorAll('#seg button')).map(b => b.dataset.m + (b.classList.contains('on') ? '*' : ''))"))
    print("url:", p.evaluate("() => document.getElementById('url').value"))
    s.shot("b-settings")

    p.goto(BASE + "/hud/universe3d.html?enter=1", wait_until="load")
    p.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=90000)
    p.wait_for_timeout(10000)
    s.shot("d-world")
    print("done")
