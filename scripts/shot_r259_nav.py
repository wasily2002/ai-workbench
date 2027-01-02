# -*- coding: utf-8 -*-
"""R259 取证：左侧「更多入口」分组标题 vs 子项的字号层级（首页 / 财务 / 链页各一张）。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

PAGES = [("home", "/hud/home.html"), ("finance", "/hud/finance.html"), ("chain", "/hud/chain3d.html")]

with wb_session(width=1440, height=900, tag="r259") as s:
    for name, path in PAGES:
        s.page.goto(BASE + path)
        s.page.wait_for_timeout(3500 if name == "chain" else 2500)
        if name == "chain":
            s.page.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=60000)
            s.page.wait_for_timeout(800)
        s.shot(f"nav-{name}")
print("done")
