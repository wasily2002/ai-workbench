# -*- coding: utf-8 -*-
"""R190c 探针：模型修订的「撤销」必须真退回上一版几何。

之前 spUndo 只认 del/redo/car/item/bld 与 bld/car 的 edit，
模型修订（kind:'edit' 但 target 不是 bld/car）会掉到 spEditBld/spEditCar 分支，
last.prev.h 是 undefined → 撤销等于把桌子改坏。这里端到端核：
  做一张 1.2 m 餐桌 → 「再高一点」→ 断言 h 变大 → undo() → 断言 h 回到 1.20 且还在原位。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

READ = """() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
  if (!a.length) return null; const o = a[a.length - 1];
  const pt = __wbSpirit.itemPts().filter(p => p.shape === 'model').pop() || {};
  return { h: +(o.bb && o.bb.h || 0).toFixed(3), x: +(pt.x || 0).toFixed(2), z: +(pt.z || 0).toFixed(2),
           n: (o.mdl && o.mdl.notes) || '', s: (o.xf && o.xf.s) || null }; }"""


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r190c") as s:
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js("() => { const b = document.querySelector('#spiritFeed .plan .pbtn.primary'); if (b) b.click(); }")
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        h0 = s.js(READ)
        print("建好:", h0)
        if not h0 or abs(float(h0["h"]) - 1.2) > 0.06:
            print("RESULT R190C-BAD-BASE")
            return 1

        s.js("() => window.__wbSpirit.handle('再高一点')")
        # 不能只 sleep：后端 revise + 换几何 + 结果帧要 2~6 s，固定等待会把"还没改完"读成"没改"
        s.wait("() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');"
               " if (!a.length) return false; const s = (a[a.length - 1].xf || {}).s || [1,1,1];"
               " return Math.abs(s[1] - 1) > 0.05; }", timeout_ms=60000)
        h1 = s.js(READ)
        print("改高:", h1)
        if not h1 or float(h1["h"]) <= float(h0["h"]) + 0.05:
            print("RESULT R190C-BAD-REVISE")
            return 1

        r = s.js("() => window.__wbSpirit.undo()")
        print("undo:", r)
        if not r or (isinstance(r, dict) and r.get("ok") is False):
            print("RESULT R190C-BAD-UNDO")
            return 1
        time.sleep(1.5)
        h2 = s.js(READ)
        print("撤销后:", h2)
        same_place = abs(float(h2["x"]) - float(h1["x"])) < 0.02 and abs(float(h2["z"]) - float(h1["z"])) < 0.02
        back = abs(float(h2["h"]) - float(h0["h"])) < 0.03
        print("原地=%s  高 %.2f → %.2f → %.2f" % (same_place, h0["h"], h1["h"], h2["h"]))
        s.shot("r190c-undo")
        ok = same_place and back
        print("RESULT R190C-PROBE-OK" if ok else "RESULT R190C-PROBE-FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
