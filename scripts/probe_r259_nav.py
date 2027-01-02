# -*- coding: utf-8 -*-
"""R259 探针：量左侧「更多入口」的分组标题与子项字号。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

JS = """() => {
  const nav = document.querySelector('#hudNav');
  const g = nav.querySelector('.morebox > b');
  const a = nav.querySelector('.morebox .grp a');
  const top = nav.querySelector('.item');
  const f = el => el ? getComputedStyle(el) : null;
  const info = el => { const c = f(el); return c ? {
    cls: el.className, text: el.textContent.trim().slice(0, 8),
    size: c.fontSize, weight: c.fontWeight, color: c.color, ls: c.letterSpacing,
    rect: [Math.round(el.getBoundingClientRect().width), Math.round(el.getBoundingClientRect().height)] } : null; };
  return { group: info(g), link: info(a), topItem: info(top),
           navFont: f(nav).fontFamily, navSize: f(nav).fontSize };
}"""

with wb_session(width=1440, height=900, tag="r259") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=60000)
    s.page.wait_for_timeout(800)
    print(s.js(JS))
print("done")
