# -*- coding: utf-8 -*-
"""R258 取证：第 7 块 3 笔邮件、Merkle 三层、邮件页「先攒着」开关。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=900, tag="r258") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=60000)
    s.page.wait_for_timeout(1200)
    s.shot("a-chain-7")

    # 选中第 7 块：方块上方长出 Merkle 树
    s.js("() => window.WBCHAIN.select(7)")
    s.page.wait_for_timeout(2500)
    s.shot("b-block7-merkle")

    # 邮件页签：批量开关 + 待打包提示
    s.js("() => window.WBCHAIN.tab('mail')")
    s.page.wait_for_timeout(1200)
    s.shot("c-mail-batch")

    # 块页签：块详情里的 Merkle 根与三笔交易
    s.js("() => window.WBCHAIN.tab('block')")
    s.page.wait_for_timeout(1200)
    s.shot("d-block-detail")
print("done")
