# -*- coding: utf-8 -*-
"""R258 取证（二）：邮件页批量开关排版 + 攒批实拍。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=900, tag="r258") as s:
    s.page.goto(BASE + "/hud/chain3d.html")
    s.page.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=60000)
    s.js("() => window.WBCHAIN.tab('mail')")
    s.page.wait_for_timeout(1200)
    s.shot("c-mail-batch")

    # 真在界面上攒两笔：勾「先攒着」→ 发信 → 不发块，看「待打包」涨
    s.js("""() => { const c = document.querySelector('#mBatch'); if (c) c.checked = true; }""")
    for i in (1, 2):
        s.js(f"""() => {{
          document.querySelector('#mTo').value = 'wasily@wb';
          document.querySelector('#mSub').value = '攒批实拍 {i}';
          document.querySelector('#mBody').value = '这一封由页面勾了「先攒着」后发出，只入池不出块。';
          document.querySelector('#mBody').dispatchEvent(new Event('input', {{bubbles:true}}));
        }}""")
        s.page.wait_for_timeout(200)
        s.js("() => document.querySelector('#btnSend').click()")
        s.page.wait_for_timeout(2500)
    s.shot("e-mail-pending")
    print(s.js("() => ({ pending: (window.WBCHAIN.state().stats||{}).pending })"))
print("done")
