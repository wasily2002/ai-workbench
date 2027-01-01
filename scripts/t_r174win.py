# -*- coding: utf-8 -*-
"""R174c 取证：自绘窗体（非浏览器窗口）+ 统一关闭。"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, wb_session

with wb_session(width=1440, height=900, tag="r174") as s:
    p = s.page
    p.goto(BASE + "/hud/universe3d.html?enter=1", wait_until="load")
    p.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=90000)
    p.wait_for_timeout(8000)
    # 开三个自己的窗体
    p.evaluate("""() => {
      WBWin.open({title:'工作台主页', url:'/hud/site.html', w:600, h:420});
      WBWin.open({title:'收录箱', url:'/hud/inbox.html', w:460, h:340});
      WBWin.open({title:'行为建模', url:'/hud/model3d.html', w:520, h:400});
    }""")
    p.wait_for_timeout(2500)
    print("win count:", p.evaluate("() => WBWin.count()"))
    print("is own window (no popup):", p.evaluate("() => document.querySelectorAll('.wbw').length"))
    s.shot("k-wins")
    # 统一关闭
    p.click(".wbw .all")
    p.wait_for_timeout(600)
    print("after closeAll:", p.evaluate("() => ({n: WBWin.count(), dom: document.querySelectorAll('.wbw').length})"))
    s.shot("l-closed")
    print("done")
