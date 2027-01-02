"""R242 收尾取证：链上三个块（备案/门牌号/邮件）+ 邮件页签 + 导航。

  $env:PYTHONPATH='D:\\wasily-work\\ai-workbench'; $env:WB_SHOT_DIR='D:\\wbshots'
  .venv\\Scripts\\python.exe scripts\\r242_chain_flow.py 8042
"""
import sys

from wb_shot import wb_session

PORT = sys.argv[1] if len(sys.argv) > 1 else "8042"
BASE = f"http://127.0.0.1:{PORT}"

with wb_session(width=1500, height=960, tag="r242") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("window.WBCHAIN && window.WBCHAIN.ready === true", timeout=25000)
    s.page.wait_for_timeout(1500)
    print("BLOCKS", s.js("window.WBCHAIN.blocks()"))
    print("ADDRS", s.js("window.WBCHAIN.state().addrs"))
    print("MAILS", s.js("window.WBCHAIN.state().mails"))
    print("EMPTY", s.js("getComputedStyle(document.getElementById('chainEmpty')).display"))
    s.shot("g-chain-3-blocks")

    s.page.click("button[data-tab='mail']")
    s.page.wait_for_timeout(1200)
    print("MAIL_PANEL", s.js("document.getElementById('panel').innerText.slice(0,120)"))
    s.shot("h-chain-mail-tab")

    s.page.click("button[data-tab='addr']")
    s.page.wait_for_timeout(900)
    s.shot("i-chain-addr-tab")
