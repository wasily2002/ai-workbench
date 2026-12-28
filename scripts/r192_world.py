# -*- coding: utf-8 -*-
"""R192 端到端：思考窗 / 一组落地 / 树 / 天空一键换档 + 撤销。

这一轮要证的四件事（全部在真页面里量，不看截图猜）：
  ① 对话建模前先出「思考窗」：至少 3 行理由 + 1 行结论，行数要真读到；
  ② 「摆个咖啡座，2 桌 4 椅」→ 7 件整组落地，件数/碰撞盒数都对得上，件与件不重叠；
  ③ 「种一棵 6 米高的树」→ 树高实测 ≈ 6.00；
  ④ 「傍晚的天空」→ 环境键一次改多个（sunAlt/sunAz/cloud/fog），撤销一次全退回。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

CLICK_OK = """() => { const cs = document.querySelectorAll('#spiritFeed .plan');
  const c = cs[cs.length - 1]; if (!c) return false;
  const b = c.querySelector('.pbtn.primary'); if (!b) return false; b.click(); return true; }"""

NPLAN = "() => document.querySelectorAll('#spiritFeed .plan').length"
NMODEL = "() => (__wbSpirit.items() || []).filter(i => i.shape === 'model').length"
THINK = "() => { const a = __wbSpirit.thinks(); return a.length ? a[a.length - 1] : null; }"


def ask(s, text, wait_ms=120000):
    """发一句话 → 等新计划卡出现 → 点最后一张 → 等 idle。"""
    n0 = s.js(NPLAN) or 0
    s.js("() => window.__wbSpirit.handle(%s)" % repr(text).replace("'", '"'))
    s.wait("() => document.querySelectorAll('#spiritFeed .plan').length > %d" % int(n0), timeout_ms=wait_ms)
    th = s.js(THINK)
    s.js(CLICK_OK)
    s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=wait_ms)
    time.sleep(0.8)
    return th


def main() -> int:
    tok = login()
    ok = True
    with wb_session(width=1440, height=900, tag="r192") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        base_n = s.js(NMODEL) or 0
        print("起始模型件:", base_n)

        # ---- ① 思考窗（单件）
        th = ask(s, "做一个 1.2 米的餐桌")
        n1 = s.js(NMODEL) or 0
        print("① 思考窗:", th)
        print("   件数 %d → %d" % (base_n, n1))
        if not th or len(th.get("lines") or []) < 3 or not th.get("foot"):
            print("!! 思考窗理由不足 3 行"); ok = False
        if n1 != base_n + 1:
            print("!! 单件没落地"); ok = False

        # ---- ② 一组：咖啡座 2 桌 4 椅
        th = ask(s, "摆个咖啡座，2 桌 4 椅")
        n2 = s.js(NMODEL) or 0
        grp = s.js("() => __wbSpirit.sceneItems()")
        boxes = s.js("() => __wbSpirit.syncBoxes()")
        print("② 一组 思考窗行数:", len((th or {}).get("lines") or []), "| 分组件数:", grp,
              "| 盒子表:", boxes, "| 累计件:", n2)
        if not grp or sum(grp.values()) < 7:
            print("!! 一组没落全（应 7 件）"); ok = False
        if int(boxes or 0) != n2:
            print("!! 碰撞盒数与件数不一致"); ok = False
        # 朝向是不是真按 90° 一档转（不是 90 rad）
        ry = s.js("() => __wbSpirit.sceneRy()")
        bad_ry = [o for o in (ry or []) if abs(o["ry"]) > 6.5]
        print("   朝向:", [round(o["ry"], 2) for o in (ry or [])][:8], "| 越界:", bad_ry)
        if bad_ry:
            print("!! 朝向单位错（度当弧度）"); ok = False

        # 件与件不重叠（按实况坐标 + bb 复算一遍，别只信后端）
        ov = s.js("""() => { const a = __wbSpirit.items().filter(i => i.shape === 'model' && i.scene);
          const pts = __wbSpirit.itemPts().filter(p => p.shape === 'model');
          const last = pts.slice(-a.length);
          const out = [];
          for (let i = 0; i < a.length; i++) for (let j = i + 1; j < a.length; j++) {
            const A = a[i].bb, B = a[j].bb, pa = last[i], pb = last[j];
            const ox = (A.w + B.w) / 2 - Math.abs(pa.x - pb.x);
            const oz = (A.d + B.d) / 2 - Math.abs(pa.z - pb.z);
            if (ox > 0.02 && oz > 0.02) out.push([a[i].name, a[j].name,
              +(Math.min(ox, oz)).toFixed(2)]);
          }
          return out; }""")
        print("   组内重叠:", ov)
        if ov:
            print("!! 组内件相叠"); ok = False

        # ---- ③ 树
        n3a = s.js(NMODEL) or 0
        th = ask(s, "种一棵 6 米高的树")
        n3 = s.js(NMODEL) or 0
        tree = s.js("""() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
          const o = a.filter(x => /树/.test(x.name || '')).pop(); return o ? +o.bb.h.toFixed(2) : null; }""")
        print("③ 树:", tree, "| 件数 %d → %d" % (n3a, n3), "| 思考行数:", len((th or {}).get("lines") or []))
        if n3 != n3a + 1 or not tree or abs(tree - 6.0) > 0.05:
            print("!! 树没按 6 米长出来"); ok = False

        # ---- ④ 天空：一次改多个键 + 一次全退
        before = s.js("() => __wbSpirit.read().delta")
        th = ask(s, "傍晚的天空")
        after = s.js("() => __wbSpirit.read().delta")
        changed = [k for k in ("sunAlt", "sunAz", "cloud", "fog") if (after or {}).get(k) != (before or {}).get(k)]
        print("④ 天空:", th)
        print("   改到的键:", changed, "| after:", {k: (after or {}).get(k) for k in ("sunAlt", "sunAz", "cloud", "fog")})
        if len(changed) < 2:
            print("!! 天空没一次改多个键"); ok = False
        if abs(float((after or {}).get("sunAlt") if (after or {}).get("sunAlt") is not None else 99) - 7) > 0.01:
            print("!! 黄昏太阳高度不是 7"); ok = False
        s.shot("r192-sky")

        u = s.js("() => window.__wbSpirit.undo()")
        time.sleep(1.2)
        rb = s.js("() => __wbSpirit.read().delta")
        same = all(abs(float((rb or {}).get(k) if (rb or {}).get(k) is not None else -999)
                       - float((before or {}).get(k) if (before or {}).get(k) is not None else -999)) < 1e-6
                   for k in ("sunAlt", "sunAz", "cloud", "fog"))
        print("   撤销:", u, "→ 回到改前:", same, {k: (rb or {}).get(k) for k in ("sunAlt", "sunAz", "cloud", "fog")})
        if not same:
            print("!! 撤销没把天空一次退回去"); ok = False

        s.shot("r192-scene")

        if errs:
            print("页面报错:", errs[:6]); ok = False
        print("RESULT R192-OK" if ok else "RESULT R192-FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
