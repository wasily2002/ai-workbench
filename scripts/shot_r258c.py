# -*- coding: utf-8 -*-
"""R258 取证（三）：界面勾「先攒着」连发三封 → 待打包 3 → 链页出块成一块。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

MARKS = ["一", "二", "三"]

with wb_session(width=1440, height=900, tag="r258") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=60000)
    s.js("() => window.WBCHAIN.tab('mail')")
    s.page.wait_for_timeout(800)
    s.js("""() => { const c = document.querySelector('#mBatch');
                    c.checked = true; c.dispatchEvent(new Event('change')); }""")

    for i, k in enumerate(MARKS):
        s.js(f"""() => {{
          document.querySelector('#mTo').value = 'wasily@wb';
          document.querySelector('#mSub').value = '界面攒批 {k}';
          document.querySelector('#mBody').value = '第 {k} 封，页面勾了「先攒着」，只入池不出块。';
        }}""")
        s.page.wait_for_timeout(150)
        s.js("() => document.querySelector('#btnSend').click()")
        s.page.wait_for_timeout(2200)
        print("after send", k, s.js("() => (window.WBCHAIN.state().stats||{}).pending"))
    s.shot("e-mail-pending")

    # 去链页签点出块，三笔一起进下一块
    s.js("() => window.WBCHAIN.tab('chain')")
    s.page.wait_for_timeout(1200)
    s.js("() => document.querySelector('#btnSeal').click()")
    s.page.wait_for_timeout(3500)
    s.shot("f-chain-after-batch")
    print("stats", s.js("() => { const x = window.WBCHAIN.state().stats;"
                       "return {h: x.height, pend: x.pending, mails: x.mails}; }"))
print("done")
