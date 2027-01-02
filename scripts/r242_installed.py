"""R242：已装插件页确认（市场装完能在这一页看到 sim.demo）。"""
import sys

from wb_shot import wb_session

PORT = sys.argv[1] if len(sys.argv) > 1 else "8042"
with wb_session(width=1500, height=960, tag="r242") as s:
    s.page.goto(f"http://127.0.0.1:{PORT}/hud/plugins.html")
    s.page.wait_for_timeout(2600)
    print("TXT", s.js("document.body.innerText.slice(0, 300)"))
    s.shot("j-installed-plugins")
