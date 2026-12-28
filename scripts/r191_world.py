# -*- coding: utf-8 -*-
"""R191 端到端：模型件的碰撞 / 落位校验 / 挪位 / 撤销。

R190 结束时模型只是个摆设：车流穿过它、人能穿过它、坐标也不在数据集里。
这一轮核五件事，全部在真页面里量：
  ① 建好一件 → Rapier 里有固定碰撞体（hasPhy），surface.modelBoxes 同步，spec.at 写进数据集；
  ② 玩家步行被它挡住（collideAt 把落点推到外廓外，偏移≈半深+0.45）；
  ③ 三种挪法都能挪：「挪到我面前」「往前 3 米」「x=2,z=70（车道会被夹回人行道）」；
  ④ 「撤销」把位置退回上一处（spec.at 一起回退）；
  ⑤ 拆掉后盒子表与刚体一起清空。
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
  return { name: o.name, at: o.at || null, h: +(o.bb && o.bb.h || 0).toFixed(2),
           x: +(pt.x || 0).toFixed(2), z: +(pt.z || 0).toFixed(2) }; }"""

# 必须点**最后一张**计划卡：挪位后对话区里还留着旧卡（截图卡也是 .plan），
# 用 querySelector 取第一个 primary 会点到历史卡上，什么都不会发生。
CLICK_OK = """() => { const cs = document.querySelectorAll('#spiritFeed .plan');
  const c = cs[cs.length - 1]; if (!c) return false;
  const b = c.querySelector('.pbtn.primary'); if (!b) return false; b.click(); return true; }"""


def main() -> int:
    tok = login()
    ok = True
    with wb_session(width=1440, height=900, tag="r191") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        # ---- ① 建一件：刚体 / 盒子表 / spec.at
        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js(CLICK_OK)
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        a = s.js(READ)
        phy = s.js("() => ({ ready: __wbSpirit.phyReady(), hasBody: __wbSpirit.hasPhy() })")
        boxes = s.js("() => __wbSpirit.syncBoxes()")
        print("① 建好:", a, "| 盒子表:", boxes, "| PHY:", phy)
        if not (a and a.get("at") and boxes == 1 and phy.get("ready") and phy.get("hasBody")):
            print("!! 刚体/盒子表/spec.at 有一样没落"); ok = False

        # ---- ② 玩家步行被挡
        c = s.js("""() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
          const o = a[a.length - 1]; const pt = __wbSpirit.itemPts().filter(p => p.shape === 'model').pop();
          const bb = o.bb; const r = __wbSpirit.collideAt(pt.x, pt.z);
          return { dx: +(r[0] - pt.x).toFixed(2), dz: +(r[1] - pt.z).toFixed(2),
                   hw: +(bb.w/2).toFixed(2), hd: +(bb.d/2).toFixed(2) }; }""")
        shift = max(abs(c["dx"]), abs(c["dz"]))
        print("② 步行推离:", c, "| 位移 %.2f m（应≈半宽或半深+0.45）" % shift)
        if not (0.65 <= shift <= 1.6):
            print("!! 桌子没挡住人"); ok = False

        # ---- ③ 挪位
        base = a
        s.js("() => window.__wbSpirit.handle('把桌子挪到我面前')")
        s.wait("() => { const pt = __wbSpirit.itemPts().filter(p=>p.shape==='model').pop();"
               " return pt && Math.hypot(pt.x - %s, pt.z - %s) > 0.5; }" % (base["x"], base["z"]), timeout_ms=60000)
        near = s.js(READ)
        dg = s.js("() => { const pt = __wbSpirit.itemPts().filter(p=>p.shape==='model').pop();"
                  " const pl = __wbSpirit.player();"
                  " return { d: +Math.hypot(pt.x - pl.x, pt.z - pl.z).toFixed(2), pl: pl }; }")
        say1 = s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-200)")
        print("③ 挪到面前:", near, "| 与玩家距离:", dg)
        print("   话:", (say1 or "").replace("\n", " / ")[-90:])
        if not (near and abs(near["x"]) >= 7.0):
            print("!! 车道没夹回人行道"); ok = False

        s.js("() => window.__wbSpirit.handle('往前 3 米')")
        s.wait("() => { const pt = __wbSpirit.itemPts().filter(p=>p.shape==='model').pop();"
               " return pt && Math.hypot(pt.x - %s, pt.z - %s) > 1.0; }" % (near["x"], near["z"]), timeout_ms=60000)
        fwd = s.js(READ)
        step = ((fwd["x"] - near["x"]) ** 2 + (fwd["z"] - near["z"]) ** 2) ** 0.5
        print("   往前 3 米:", fwd, "| 位移 %.2f m" % step)
        if not (2.0 <= step <= 4.0):
            print("!! 往前 3 米 位移不对"); ok = False

        s.js("() => window.__wbSpirit.handle('挪到 x=2,z=70')")
        time.sleep(4.0)
        lane = s.js(READ)
        print("   挪到车道 x=2:", lane)
        if not (lane and abs(lane["x"]) >= 7.0):
            print("!! 车道没有被夹回人行道"); ok = False

        # ---- ④ 撤销挪位
        r = s.js("() => window.__wbSpirit.undo()")
        time.sleep(1.5)
        back = s.js(READ)
        same = abs(back["x"] - fwd["x"]) < 0.06 and abs(back["z"] - fwd["z"]) < 0.06
        print("④ 撤销:", r, "→", back, "| 回到上一处:", same)
        if not same:
            print("!! 撤销没退回上一处"); ok = False

        s.shot("r191-move")

        # ---- ⑤ 拆掉（走计划卡，要确认）
        # 坑：历史计划卡常驻对话区，`!!document.querySelector('.plan')` 会立刻为真，
        # 于是点到旧卡上什么都不发生。必须等「卡片数比刚才多」再点。
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)
        n0 = s.js("() => document.querySelectorAll('#spiritFeed .plan').length")
        s.js("() => window.__wbSpirit.handle('拆掉')")
        s.wait("() => document.querySelectorAll('#spiritFeed .plan').length > %d" % int(n0 or 0), timeout_ms=60000)
        s.js(CLICK_OK)
        s.wait("() => (__wbSpirit.items() || []).filter(i => i.shape === 'model').length === 0", timeout_ms=60000)
        left = s.js("() => (__wbSpirit.items() || []).filter(i => i.shape === 'model').length")
        boxes2 = s.js("() => __wbSpirit.syncBoxes()")
        print("⑤ 拆掉后 模型件:", left, "盒子表:", boxes2)
        if not (int(left or 0) == 0 and int(boxes2 or 0) == 0):
            print("!! 拆掉后还有残留"); ok = False

        if errs:
            print("页面报错:", errs[:5]); ok = False
        print("RESULT R191-OK" if ok else "RESULT R191-FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
