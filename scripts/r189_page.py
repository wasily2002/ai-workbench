# -*- coding: utf-8 -*-
"""直接打开 model3d.html?prompt=... 看它自己能不能起来（绕开副驾窗体，先排页面自身）。"""
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

BRIEF = "做一个 600×400×10 的铝板，四角各一个孔"
tok = login()
url = BASE + "/hud/model3d.html?prompt=" + urllib.parse.quote(BRIEF)
errs = []

with wb_session(width=1280, height=800, tag="r189") as s:
    s.page.on("console", lambda m: errs.append("%s %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
    s.page.on("pageerror", lambda e: errs.append("pageerror " + str(e)))
    s.page.goto(url, wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    time.sleep(8)
    print("errs:", errs[:8])
    print("canvas:", s.js("() => { const c=document.querySelector('canvas'); "
                          "return c ? [c.width, c.height, c.clientWidth, c.clientHeight] : null; }"))
    print("body text:", s.js("() => document.body.innerText.replace(/\\n+/g,' / ').slice(0, 500)"))
    s.shot("c-page")
print("RESULT PAGE-OK")
