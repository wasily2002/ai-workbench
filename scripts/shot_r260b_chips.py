# -*- coding: utf-8 -*-
"""R260 取证（二）：空对话的推荐问法 + 一轮真实对话的最终排版。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=940, tag="r260") as s:
    s.page.goto(BASE + "/hud/home.html")
    s.page.wait_for_function("() => !!document.querySelector('#ask textarea')", timeout=30000)
    s.page.wait_for_timeout(1000)
    s.shot("d-empty-chips")
    print(s.js("""() => { const b = document.querySelector('.qchips');
      return b ? {n: b.children.length, show: getComputedStyle(b).display,
                  w: Math.round(b.getBoundingClientRect().width)} : null; }"""))

    # 点第一个胶囊，直接发
    s.js("() => document.querySelector('.qchips button').click()")
    s.page.wait_for_timeout(1200)
    print(s.js("""() => ({ chips: (document.querySelector('.qchips') || {}).style,
                          u: document.querySelectorAll('#thread .m.u').length })"""))
    s.shot("e-chips-sent")
print("done")
