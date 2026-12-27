"""R149 取证：抓起来扔出去。

验的是「抛掷真的进求解器，而不是沿抛物线插值」：
  同一初速 v0=8 m/s、同一落差 H=1.5 m 水平抛出，
  射程必须 ≈ v0·sqrt(2H/g)。地球 8.86 m、火星 14.4 m（1/sqrt(g) 关系），
  若谁在图里写死了一条抛物线，两边射程会一样。

另跑一遍产品路径：抽屉「放进世界」→ 按 Q 拿起 → 按 Q 扔出 → 物体落地停下。

跑法：.venv\\Scripts\\python.exe scripts\\r149_throw.py
成功标志：RESULT THROW-OK，地球/火星射程误差 <= 8%，且 range_mars/range_earth ∈ [1.52, 1.72]
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.wb_shot import login, wb_session  # noqa: E402

STAT = "() => JSON.stringify(window.__wbPhy.stat())"


def main() -> int:
    tag = "r149"
    with wb_session(width=1280, height=900, tag=tag) as s:
        tok = login()
        s.goto_world(tier="high", token=tok, land=True)
        s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
        st = json.loads(s.js(STAT))
        print("engine:", st.get("ver"), "g:", st.get("g"), "planet:", st.get("planet"))

        # --- 对照实验：同初速、同落差，两种重力 ---
        res = {}
        for key in ("earth", "mars"):
            for attempt in range(2):   # headless 下 4.3 MB wasm + 大量刚体偶发崩渲染进程，重试一次
                try:
                    raw = s.page.evaluate(
                        "async (k) => JSON.stringify(await window.__wbPhy.throwTest(k, 8, 1.5))", key)
                    d = json.loads(raw) if isinstance(raw, str) else raw
                    res[key] = d
                    print(f"[{key}] g={d['g']:.3f} via={d.get('via')} t={d['t']} theo={d['theo_t']:.4f} "
                          f"range={None if d['range'] is None else round(d['range'], 3)} "
                          f"theo_range={round(d['theo_range'], 3)} err={d['err']}")
                    break
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] attempt {attempt + 1} failed: {type(e).__name__}")
                    s.wait("() => true", 1500)

        # --- 产品路径：放一个物体 → Q 抓 → Q 扔 ---
        # headless 里 rAF 会被节流（肉眼表现为物体"卡在半空"），所以这里用页面自己的
        # __wbPhy.tick(1/60) 手动推进同一个 tick 函数：线上 60 fps 走的就是这条路径。
        push = "() => { for (let i = 0; i < 30; i++) window.__wbPhy.tick(1 / 60); return window.__wbPhy.stat().steps; }"
        s.js("() => { const b = document.getElementById('btnScene'); const d = document.getElementById('sceneDrawer');"
             " if (b && d && !d.classList.contains('on')) b.click(); return 'ok'; }")
        s.wait("() => document.getElementById('sceneDrawer')?.classList.contains('on')", 8000)
        s.js("() => { const b = document.getElementById('itemAdd'); if (!b) return 'no-btn'; b.click(); return 'ok'; }")
        s.wait("() => { const st = window.__wbPhy.stat(); return st.dropped > 0; }", 45000)
        for _ in range(4):
            s.js(push)
        print("dropped:", s.js(STAT)[:300])
        s.wait("() => true", 800)     # 等生成流程的延迟回调走完，别再改玩家位置

        # 站到物体正前方 3.2 m、朝向它，等两帧让 frame() 把 surface.px/yaw 写进相机，再抓。
        # surface() 返回的是快照副本，改它不动相机，必须走 __uni3d.pos / view。
        grabbed = s.page.evaluate("""async () => { try {
            const pts = window.__wbSpirit.itemPts(); if (!pts.length) return 'no-item';
            const o = pts[pts.length - 1];
            const u = window.__uni3d;
            u.pos(o.x, o.z - 3.2);
            u.view(Math.atan2(o.y - u.surface().py, 3.2), Math.PI);   // view(pitch, yaw)：面朝 +Z
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            const sf = u.surface();
            return JSON.stringify({ o: o, at: [+sf.px.toFixed(2), +sf.pz.toFixed(2), +sf.yaw.toFixed(2)],
                                    grab: window.__wbPhy.grab(), diag: window.__wbPhy.diag() });
        } catch (e) { return 'ERR:' + e.message } }""")
        print("grab:", grabbed)
        g = (json.loads(grabbed).get("grab") if grabbed.startswith("{") else None)
        print("held:", s.js(STAT)[:400])
        for _ in range(3):
            s.js(push)          # 拿着时也要推进，kinematic 目标才会落到模型上
        s.shot("r149-held")

        # 拿 1.2 s 蓄力再扔
        s.wait("() => true", 1200)
        th = s.js("() => JSON.stringify(window.__wbPhy.throw())")
        print("throw:", th)
        # 放手之后完全交给求解器：逐段推进同一个 tick，记它飞到哪、停在哪
        track = []
        for _ in range(6):
            s.js("() => { for (let i = 0; i < 30; i++) window.__wbPhy.tick(1 / 60); return 'ok'; }")
            dgt = json.loads(s.js("() => JSON.stringify(window.__wbPhy.diag())"))
            bt = (dgt.get("bodies") or [{}])[0]
            track.append(bt)
            print("  +0.5s pos=%s vel=%s rest=%s" % (bt.get("pos"), bt.get("vel"), bt.get("rest")))
        st3 = json.loads(s.js(STAT))
        print("after throw:", json.dumps(st3, ensure_ascii=False)[:400])
        pos = (track[-1].get("pos") if track else None) or [None, None, None]
        moved = None
        if grabbed.startswith("{"):
            o0 = json.loads(grabbed)["o"]
            o0x, o0z, o0y = o0["x"], o0["z"], o0["y"]
            moved = round(((pos[0] - o0x) ** 2 + (pos[2] - o0z) ** 2) ** 0.5, 3)
            print("displacement:", moved, "m | rest y:", pos[1],
                  "| 落地中心高度:", round(o0y - 0.3, 3))
        s.shot("r149-thrown")
        # 站远一点看落点（证明它躺在路上，不是被删了）
        s.js("""(() => { const u = window.__uni3d; u.pos(%f, %f); u.view(-0.22, Math.PI); return 'ok'; })()"""
             % (pos[0], pos[2] - 7.0))
        s.wait("() => true", 900)
        s.shot("r149-landed")

        e, m = res.get("earth") or {}, res.get("mars") or {}
        ratio = (m.get("range") / e.get("range")) if (e.get("range") and m.get("range")) else None
        settled = bool(track and track[-1].get("rest") is True)
        flew = moved is not None and moved >= 2.5
        ok = (e.get("err") is not None and e["err"] <= 0.08
              and m.get("err") is not None and m["err"] <= 0.08
              and ratio is not None and 1.52 <= ratio <= 1.72
              and g == "ok" and st3.get("held") is False and flew and settled)
        theo_ratio = None
        if e.get("theo_range"):
            theo_ratio = round(m["theo_range"] / e["theo_range"], 3)
        print(f"ratio mars/earth = {None if ratio is None else round(ratio, 3)} (理论 {theo_ratio})")
        print("RESULT", "THROW-OK" if ok else "THROW-FAIL",
              f"earth_err={None if e.get('err') is None else round(e['err']*100,1)}%",
              f"mars_err={None if m.get('err') is None else round(m['err']*100,1)}%",
              "ratio", None if ratio is None else round(ratio, 3),
              "grab", g, "displacement", moved, "settled", settled)
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
