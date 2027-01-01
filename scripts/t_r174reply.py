# -*- coding: utf-8 -*-
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session

with wb_session(width=1440, height=900, tag="r174") as s:
    p = s.page
    p.goto(BASE + "/", wait_until="load")
    p.wait_for_selector("#ask textarea", timeout=15000)
    p.fill("#ask textarea", "用一句话说明你能做什么")
    p.click("#ask .send")
    p.wait_for_function("() => !!document.querySelector('#thread .m.a')", timeout=150000)
    p.wait_for_timeout(3000)
    print("reply:", p.evaluate(
        "() => { const a=document.querySelector('#thread .m.a'); return a ? a.textContent : '' }"))
    s.shot("j-reply")
    print("done")
