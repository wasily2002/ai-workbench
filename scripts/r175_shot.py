# -*- coding: utf-8 -*-
"""R175 取证：加工仿真页（材料→工序链→刀真的削料）。"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("WB_SHOT_DIR", r"D:\wbshots")
import wb_shot

def st(s):
    return s.js("() => JSON.stringify(window.__mach ? window.__mach.state : null)")

with wb_shot.wb_session(width=1440, height=900, tag="r175") as s:
    s.page.goto(wb_shot.BASE + "/hud/machining.html", wait_until="domcontentloaded")
    s.page.wait_for_function("() => !!window.__mach && !!window.__mach.plan", timeout=45000)
    s.page.wait_for_selector("#steps .step", timeout=20000)
    print("plan0:", s.js("() => JSON.stringify(window.__mach.plan.steps.map(x=>x.label))"))
    print("sum0:", s.js("() => document.getElementById('sum').innerText"))
    print("removed-before:", s.js("() => window.__mach.removed()"), "minY:", s.js("() => window.__mach.minY()"))
    s.shot("a-plan")

    # 走刀 3 s
    s.page.click("#play")
    time.sleep(3.0)
    print("state-mid:", st(s))
    print("removed-after:", s.js("() => window.__mach.removed()"), "minY:", s.js("() => window.__mach.minY()"))
    s.shot("b-milling")

    # 继续走完
    time.sleep(4.0)
    print("state-end:", st(s))
    print("removed-end:", s.js("() => window.__mach.removed()"), "minY:", s.js("() => window.__mach.minY()"))
    s.shot("c-milled")

    # 换铝、换工序
    s.page.select_option("#mat", "alu6061")
    s.page.click("#go")
    time.sleep(2.0)
    print("alu-sum:", s.js("() => document.getElementById('sum').innerText"))
    print("alu-steps:", s.js("() => JSON.stringify(window.__mach.plan.steps.map(x=>[x.label,x.n||null,x.vf||null]))"))
    s.page.click("#play")
    time.sleep(3.0)
    print("alu-removed:", s.js("() => window.__mach.removed()"))
    s.shot("d-alu")

    # 刻字这一刀（松木）
    s.page.select_option("#mat", "wood_pine")
    s.page.fill("#prompt", "刻字")
    s.page.evaluate("() => document.querySelectorAll('#feats button').forEach(b=>b.classList.remove('on'))")
    s.page.click("#go")
    time.sleep(2.0)
    idx = s.js("() => { const st=window.__mach.plan.steps; for(let i=0;i<st.length;i++){ if(/刻/.test(st[i].label)) return i } return -1 }")
    print("carve-idx:", idx)
    if idx >= 0:
        s.page.click("#steps .step:nth-child(%d)" % (idx + 1))
        time.sleep(3.0)
        print("carve-state:", st(s))
        s.page.click("#play")
        time.sleep(6.5)
        print("carve-removed:", s.js("() => window.__mach.removed()"), "minY:", s.js("() => window.__mach.minY()"))
        s.shot("e-carve")

    # 锯切这一刀
    s.page.click("#steps .step:nth-child(1)")
    time.sleep(2.0)
    s.page.click("#play")
    time.sleep(2.5)
    print("saw-removed:", s.js("() => window.__mach.removed()"), "minY:", s.js("() => window.__mach.minY()"))
    s.shot("f-saw")

    # 导出工艺卡
    try:
        with s.page.expect_download(timeout=8000) as dl:
            s.page.click("#export")
        d = dl.value
        p = r"D:\wbshots\r175-card.md"
        d.save_as(p)
        print("card:", p, os.path.getsize(p), "bytes")
    except Exception as e:
        print("export fail:", e)

    # 侧栏入口在不在
    print("nav-has:", s.js("() => Array.from(document.querySelectorAll('#hudNav a')).map(a=>a.textContent).join('|')"))

print("RESULT R175-OK")
