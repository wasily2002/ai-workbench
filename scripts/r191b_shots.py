# -*- coding: utf-8 -*-
"""R191 补拍两张证据：① 步行被建模件挡住（推离）后的画面；② 拆掉后世界恢复空场。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

CLICK_OK = """() => { const cs = document.querySelectorAll('#spiritFeed .plan');
  const c = cs[cs.length - 1]; if (!c) return false;
  const b = c.querySelector('.pbtn.primary'); if (!b) return false; b.click(); return true; }"""


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r191b") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js(CLICK_OK)
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)

        s.js("() => window.__wbSpirit.handle('把桌子挪到我面前')")
        time.sleep(5.0)
        # 站到桌子正前方 1.2 m，再"往前走"一步看被推离
        blocked = s.js("""() => { const it = __wbSpirit.items().find(i => i.shape === 'model');
          if (!it) return null; const p = __wbSpirit.player();
          const box = __wbSpirit.modelBoxes()[0];
          return { at: { x: it.x, z: it.z }, pl: p, box: box,
                   push: __wbSpirit.collideAt(box.x - (box.hw + 0.45 - 0.05), box.z) }; }""")
        print("碰撞读数:", blocked)
        # 机位取到那件上（「去看它干活」），才拍得到桌子本身
        s.js("() => window.__wbSpirit.handle('去看它干活')")
        time.sleep(3.5)
        s.shot("r191-b-collide")

        n0 = s.js("() => document.querySelectorAll('#spiritFeed .plan').length")
        s.js("() => window.__wbSpirit.handle('拆掉')")
        s.wait("() => document.querySelectorAll('#spiritFeed .plan').length > %d" % int(n0 or 0), timeout_ms=60000)
        s.js(CLICK_OK)
        s.wait("() => (__wbSpirit.items() || []).filter(i => i.shape === 'model').length === 0", timeout_ms=60000)
        s.page.wait_for_timeout(1500)
        s.shot("r191-c-empty")
        print("拆完 件数:", s.js("() => __wbSpirit.items().length"), "盒子:", s.js("() => __wbSpirit.syncBoxes()"))
        if errs:
            print("报错:", errs[:4])
        print("RESULT R191B-OK")
        return 0


if __name__ == "__main__":
    sys.exit(main())
