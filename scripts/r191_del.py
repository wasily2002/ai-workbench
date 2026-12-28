# -*- coding: utf-8 -*-
"""R191 拆句为什么没删：只看 log 尾部 / pending / 点击 / 之后的件数与话。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r191x") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js("""() => { const cs = document.querySelectorAll('#spiritFeed .plan');
          cs[cs.length-1].querySelector('.pbtn.primary').click(); }""")
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        print("建好件数:", s.js("() => __wbSpirit.items().length"))

        s.js("() => window.__wbSpirit.handle('拆掉')")
        time.sleep(2.0)
        print("计划卡数:", s.js("() => document.querySelectorAll('#spiritFeed .plan').length"))
        print("log 尾部 kind:", s.js("() => JSON.stringify((__wbSpirit.read().delta.log||[]).slice(-4).map(l=>l.kind))"))
        clicked = s.js("""() => { const cs = document.querySelectorAll('#spiritFeed .plan');
          const c = cs[cs.length-1]; if (!c) return 'no-card';
          const b = c.querySelector('.pbtn.primary'); if (!b) return 'no-btn';
          if (b.disabled) return 'disabled'; b.click(); return 'clicked'; }""")
        print("点击:", clicked)
        for i in range(6):
            time.sleep(1.5)
            print("  t=%4.1fs state=%s items=%s" % (i * 1.5 + 1.5,
                  s.js("() => __wbSpirit.state()"), s.js("() => __wbSpirit.items().length")))
        print("话:", (s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-240)") or "").replace("\n", " / "))

        print("直接 spDel('item'):", s.js("() => JSON.stringify(__wbSpirit.del('item'))"))
        time.sleep(1.0)
        print("直接拆后件数:", s.js("() => __wbSpirit.items().length"), "盒子:", s.js("() => __wbSpirit.syncBoxes()"))
        if errs:
            print("报错:", errs[:4])
        print("RESULT R191X-OK")
        return 0


if __name__ == "__main__":
    sys.exit(main())
