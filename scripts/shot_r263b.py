# -*- coding: utf-8 -*-
"""R263 补图：合规面板滚到底，把「备案号怎么拿」的三步说明拍下来。"""
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=900, tag="r263") as s:
    page = s.page
    page.goto(BASE + "/hud/chain3d.html")
    page.wait_for_timeout(4500)
    for b in page.query_selector_all("[data-tab]"):
        if "gov" in (b.get_attribute("data-tab") or ""):
            b.click()
            break
    page.wait_for_timeout(2500)
    print(page.evaluate("""() => {
      const els = [...document.querySelectorAll('div, section, aside')]
        .filter(e => e.scrollHeight > e.clientHeight + 40 && e.clientHeight > 200);
      const w = els.map(e => ({cls: e.className, sh: e.scrollHeight, ch: e.clientHeight}));
      return w.slice(0, 5);
    }"""))
    ok = page.evaluate("""() => {
      const want = [...document.querySelectorAll('div.hint')]
        .find(e => e.textContent.includes('这个号只能你去申请'));
      if (!want) return 'no hint node';
      want.scrollIntoView({block: 'center'});
      return want.textContent.slice(0, 60);
    }""")
    print("定位：", ok)
    page.wait_for_timeout(800)
    s.shot("d-compliance-hint")
    print("已截图")
