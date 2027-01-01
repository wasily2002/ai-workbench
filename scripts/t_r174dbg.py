# -*- coding: utf-8 -*-
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session

with wb_session(width=1280, height=860, tag="r174dbg") as s:
    p = s.page
    msgs = []
    p.on("console", lambda m: msgs.append(m.type + ": " + m.text))
    p.on("requestfailed", lambda r: msgs.append("FAILED " + r.url))
    p.goto(BASE + "/", wait_until="load")
    p.wait_for_timeout(2500)
    print("WBComposer:", p.evaluate("() => typeof window.WBComposer"))
    print("ask el:", p.evaluate("() => { const e=document.getElementById('ask'); return e ? e.outerHTML.slice(0,120) : 'null' }"))
    print("scripts:", p.evaluate("() => Array.from(document.scripts).map(x => x.src.split('/').pop())"))
    print("console:", msgs[:20])
    p.screenshot(path=r"D:\wbshots\r174dbg.png")
