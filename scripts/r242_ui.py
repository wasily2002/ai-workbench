"""R242 取证：导航三组 / 门牌号链空态与首块 / 插件市场可用。

跑法：
  $env:PYTHONPATH='D:\\wasily-work\\ai-workbench'; $env:WB_SHOT_DIR='D:\\wbshots'
  .venv\\Scripts\\python.exe scripts\\r242_ui.py 8042
"""
import os
import sys

from wb_shot import wb_session

PORT = sys.argv[1] if len(sys.argv) > 1 else "8042"
BASE = f"http://127.0.0.1:{PORT}"

with wb_session(width=1500, height=960, tag="r242") as s:
    # 1) 导航：三组、每项带说明
    s.page.goto(BASE + "/hud/home.html")
    s.page.wait_for_selector("#hudNav .morebox", timeout=15000)
    nav = s.js("""(() => [...document.querySelectorAll('#hudNav .morebox .grp')].map(g => ({
        title: (g.previousElementSibling||{}).textContent || '',
        items: [...g.querySelectorAll('a')].map(a => [a.textContent.trim(), a.getAttribute('title')||''])
      })))()""")
    print("NAV_GROUPS", nav)
    s.shot("a-nav-groups")

    # 2) 门牌号链：有块之后 3D 长出方块（先看空态用 ?empty 无从构造，这里直接看现状）
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("window.WBCHAIN && window.WBCHAIN.ready === true", timeout=25000)
    s.page.wait_for_timeout(1200)
    st = s.js("window.WBCHAIN.state().stats")
    print("CHAIN_STATS", st)
    print("CHAIN_BLOCKS", s.js("window.WBCHAIN.blocks()"))
    s.shot("b-chain3d-block1")

    # 3) 插件市场：列表 + 已装标记
    s.page.goto(BASE + "/hud/market.html")
    s.page.wait_for_timeout(2500)
    txt = s.js("document.querySelector('main') ? document.querySelector('main').innerText.length : 0")
    print("MARKET_TEXT_LEN", txt)
    print("MARKET_ROWS", s.js("document.querySelectorAll('#list .row').length"))
    print("MARKET_META", s.js("document.getElementById('regMeta').innerText"))
    s.shot("c-market")
