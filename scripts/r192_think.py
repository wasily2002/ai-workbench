# -*- coding: utf-8 -*-
"""R192 思考窗的界面截图：精灵面板里那张「🧠 我在想……」逐条出现的卡。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

NPLAN = "() => document.querySelectorAll('#spiritFeed .plan.think').length"


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r192t") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        # 打开精灵，先问一组（思考窗行数最多），再问天空
        s.js("() => __wbSpirit.open(true)")
        time.sleep(1.0)
        n0 = s.js(NPLAN) or 0
        s.js("() => window.__wbSpirit.handle('摆个咖啡座，2 桌 4 椅')")
        s.wait("() => document.querySelectorAll('#spiritFeed .plan.think').length > %d" % int(n0), timeout_ms=90000)
        time.sleep(2.2)      # 让 6 行按 0.32 s 的节奏逐条出完
        # 对话区默认滚到底（计划卡在那），思考卡会被挤出视野 —— 截前把它滚到中间
        s.js("() => { const cs = document.querySelectorAll('#spiritFeed .plan.think');"
             " const c = cs[cs.length - 1]; if (c) c.scrollIntoView({ block: 'center' }); return true; }")
        time.sleep(0.8)
        s.shot("r192-think")
        print("think cards:", s.js("() => __wbSpirit.thinks().length"))
        print("last:", s.js("() => { const a = __wbSpirit.thinks(); return a[a.length - 1]; }"))

        n1 = s.js(NPLAN) or 0
        s.js("() => window.__wbSpirit.handle('傍晚的天空')")
        s.wait("() => document.querySelectorAll('#spiritFeed .plan.think').length > %d" % int(n1), timeout_ms=90000)
        time.sleep(1.8)
        s.js("() => { const cs = document.querySelectorAll('#spiritFeed .plan.think');"
             " const c = cs[cs.length - 1]; if (c) c.scrollIntoView({ block: 'center' }); return true; }")
        time.sleep(0.8)
        s.shot("r192-skycard")
        print("last:", s.js("() => { const a = __wbSpirit.thinks(); return a[a.length - 1]; }"))
        if errs:
            print("报错:", errs[:4])
        print("RESULT R192T-OK")
        return 0


if __name__ == "__main__":
    sys.exit(main())
