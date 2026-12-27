# -*- coding: utf-8 -*-
"""R175 刻字调试：字形位图有没有建、扫描线到哪、削掉多少。"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("WB_SHOT_DIR", r"D:\wbshots")
import wb_shot

with wb_shot.wb_session(width=1440, height=900, tag="r175dbg") as s:
    s.page.goto(wb_shot.BASE + "/hud/machining.html", wait_until="domcontentloaded")
    s.page.wait_for_function("() => !!window.__mach && !!window.__mach.plan", timeout=45000)
    s.page.fill("#prompt", "刻字")
    s.page.click("#go")
    time.sleep(2.0)
    idx = s.js("() => { const st=window.__mach.plan.steps; for(let i=0;i<st.length;i++){ if(/刻/.test(st[i].label)) return i } return -1 }")
    print("idx", idx)
    s.page.click("#steps .step:nth-child(%d)" % (idx + 1))
    time.sleep(2.0)
    print("carve0", s.js("() => JSON.stringify(window.__mach.carve())"))
    print("state", s.js("() => JSON.stringify(window.__mach.state)"))
    s.page.click("#play")
    for k in range(4):
        time.sleep(1.2)
        print(k, "state", s.js("() => JSON.stringify(window.__mach.state)"),
              "carve", s.js("() => JSON.stringify(window.__mach.carve())"),
              "rm", s.js("() => JSON.stringify(window.__mach.removed())"))
    s.shot("carve")
print("RESULT DONE")
