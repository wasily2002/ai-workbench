# -*- coding: utf-8 -*-
"""R153 诊断：街面构件的静态碰撞体到底建在哪儿、车的碰撞盒到底能不能碰到它。

前面的 B 项（撞垃圾桶）测出来"车心停在桶前 1.45 m"——但车是倒着走的（车头朝 +X），
车尾其实已经越过桶心。要先弄清两件事：
  1. 桶的 collider 在 Rapier 里的真实位置与尺寸；
  2. 车盒与桶盒是不是真的重叠。
"""
import os
import sys
import json
import time

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from scripts.wb_shot import login, wb_session   # noqa: E402

TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120);"
        " window.__wbVeh.stepPeds(1 / 20); return 'ok'; }")


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


def main():
    with wb_session(width=900, height=620, tag="probe") as s:
        s.goto_world(token=login())
        for _ in range(60):
            if s.js("() => window.__wbPhy && window.__wbPhy.stat().ready ? 1 : 0"):
                break
            time.sleep(0.5)
        print("PHY ready", flush=True)

        # ① 取一件**靠近城中心**的垃圾桶（启发式：|x|+|z| 最小），回读它 collider 的真实位置/尺寸
        info = s.js("""() => {
          const all = window.__wbVeh.propDbg(-1, 100000);
          const bins = all.near.filter(c => c.k === 1)
            .map(c => ({ c, d: Math.abs(c.x) + Math.abs(c.z) })).sort((a, b) => a.d - b.d);
          const bin = bins[0].c;
          const near = all.near.filter(c => Math.hypot(c.x - bin.x, c.z - bin.z) < 2.0);
          return JSON.stringify({ bin, total: all.n, near, bins: bins.slice(0, 3).map(o => o.d) });
        }""")
        if isinstance(info, str):
            info = json.loads(info)
        print("A 桶 %s" % info["bin"], flush=True)
        print("   propColl 共 %d 个，桶 2 m 内 %d 个；最近的三个桶 |x|+|z| = %s" %
              (info["total"], len(info["near"]), info["bins"]), flush=True)
        for c in info["near"]:
            print("   ", c, flush=True)

        # ② 先量「桶脚下那一点的物理地面」离桶底差多少（视觉 y 与物理地形是否同口径）
        b = info["bin"]
        s.js("() => window.__uni3d.drive(true)")
        run(s, 0.6)
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({b['x'] + 0.01:.2f}, {b['z']:.2f}, 0))")
        run(s, 0.6)
        g0 = J(s, "window.__wbVeh.rig()")
        print("A2 桶所在点落车：车心 y=%.2f，桶底 y=%.2f，差 %.2f m（应≈车心高 %.2f）"
              % (g0["y"], b["my"], g0["y"] - b["my"], 0.70), flush=True)
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({b['x'] + 6:.2f}, {b['z']:.2f}, {-1.5707963}))")
        run(s, 0.5)
        s.js("() => window.__wbVeh.setVel(-6.9, 0, 0)")
        rows = []
        for i in range(30):
            run(s, 0.05)
            r = J(s, "window.__wbVeh.rig()")
            r["gap"] = round(abs(r["x"] - b["x"]) - 2.15 - 0.35, 2)   # >0 未接触，<0 已重叠
            rows.append(r)
        print("B 逼近过程（gap = 车心距 - 半车长 - 桶半宽，负值=重叠）", flush=True)
        for r in rows:
            print("   ", r, flush=True)

        s.shot("diag")


if __name__ == "__main__":
    main()
