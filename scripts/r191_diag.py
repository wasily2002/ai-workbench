# -*- coding: utf-8 -*-
"""R191 诊断：挪位句与拆句到底被谁吃了 + PHY 的字段实况。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402


def q(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r191d") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        for t in ["往前 3 米", "拆掉", "挪到 x=2,z=70", "把桌子挪到我面前", "往后 2 米"]:
            print("%-14s parse=%s" % (t, s.js("() => JSON.stringify(__wbSpirit.parse('%s'))" % q(t))))
        print("PHY:", s.js("() => ({ ready: __wbSpirit.phyReady() })"))

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js("() => { const b = document.querySelector('#spiritFeed .plan .pbtn.primary'); if (b) b.click(); }")
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        print("建好:", s.js("() => JSON.stringify(__wbSpirit.items().filter(i=>i.shape==='model'))"))
        print("hasPhy:", s.js("() => __wbSpirit.hasPhy()"), "PHY.ready:", s.js("() => __wbSpirit.phyReady()"))

        for t in ["往前 3 米", "把桌子挪到我面前"]:
            before = s.js("() => JSON.stringify(__wbSpirit.itemPts().filter(p=>p.shape==='model').pop())")
            s.js("() => window.__wbSpirit.handle('%s')" % q(t))
            time.sleep(3.0)
            after = s.js("() => JSON.stringify(__wbSpirit.itemPts().filter(p=>p.shape==='model').pop())")
            tail = s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-160)")
            print("\n[%s]\n  before=%s\n  after =%s\n  say: %s" % (t, before, after, (tail or "").replace("\n", " / ")))

        print("\n拆前:", s.js("() => JSON.stringify(__wbSpirit.items().map(i=>({s:i.shape,n:i.name})))"))
        s.js("() => window.__wbSpirit.handle('拆掉')")
        time.sleep(2.0)
        print("拆后:", s.js("() => JSON.stringify(__wbSpirit.items().map(i=>({s:i.shape,n:i.name})))"))
        print("say:", s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-160)"))
        if errs:
            print("页面报错:", errs[:5])
        print("RESULT R191-DIAG-OK")
        return 0


if __name__ == "__main__":
    sys.exit(main())
