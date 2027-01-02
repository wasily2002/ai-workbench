"""R242 空态取证：全新工作区（链高 0）打开门牌号链，看到的是引导卡，不是黑屏；
点「铸第一块」→ 长出 #1 块 → 空态消失。外加 /hud/ 撤下提示条。

  $env:PYTHONPATH='D:\\wasily-work\\ai-workbench'; $env:WB_SHOT_DIR='D:\\wbshots'
  .venv\\Scripts\\python.exe scripts\\r242_empty.py 8043
"""
import sys

from wb_shot import wb_session

PORT = sys.argv[1] if len(sys.argv) > 1 else "8043"
BASE = f"http://127.0.0.1:{PORT}"

with wb_session(width=1500, height=960, tag="r242") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("window.WBCHAIN && window.WBCHAIN.ready === true", timeout=25000)
    s.page.wait_for_timeout(800)
    print("EMPTY_VISIBLE", s.js("getComputedStyle(document.getElementById('chainEmpty')).display"))
    print("BLOCKS0", s.js("window.WBCHAIN.blocks()"))
    s.shot("d-chain-empty")

    s.page.click("#btnFirstSeal")
    s.page.wait_for_function("window.WBCHAIN.blocks().length > 0", timeout=40000)
    s.page.wait_for_timeout(1600)
    print("BLOCKS1", s.js("window.WBCHAIN.blocks()"))
    print("EMPTY_AFTER", s.js("getComputedStyle(document.getElementById('chainEmpty')).display"))
    print("HINT", s.js("document.getElementById('ceHint').innerText"))
    s.shot("e-chain-first-block")

    # /hud/ 落在旧的驾驶舱页：应当看到「已撤下」说明条而不是莫名其妙的仪表盘
    s.page.goto(BASE + "/hud/")
    s.page.wait_for_timeout(1500)
    print("RETIRED_BAR", s.js("(document.getElementById('wbRetired')||{}).innerText || ''"))
    s.shot("f-retired-banner")
