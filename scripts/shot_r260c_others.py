# -*- coding: utf-8 -*-
"""R260 旁证：副驾页与邮箱对话页的对话区现状（判断是否也要按豆包式收口）。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=900, tag="r260") as s:
    for name, path in (("copilot", "/hud/copilot.html"), ("mailchat", "/hud/mailchat.html")):
        s.page.goto(BASE + path)
        s.page.wait_for_timeout(3500)
        s.shot(f"z-{name}")
        print(name, s.js("""() => {
          const box = document.querySelector('.msg, .m, .bubble');
          const cs = box ? getComputedStyle(box) : null;
          return box ? {cls: box.className, bg: cs.backgroundColor, border: cs.borderTopWidth,
                        radius: cs.borderTopLeftRadius, maxw: cs.maxWidth} : 'no .msg found';
        }"""))
print("done")
