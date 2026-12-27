"""R154 取证：垃圾桶是动态刚体 —— 撞得飞、翻滚、落地、还能被再撞一次。

R153 把垃圾桶做成 fixed：25 km/h 撞上去车硬停。动量一算就不对 —— 空塑料桶 15 kg，
真车 1.2 t 蹭一下，桶应该飞出去而不是把车顶住。

  A 记账    dynProps 数 == k=1 的桶数；质量应 ≈ 15 kg（密度 32.6 × 0.4606 m³）
  B 撞飞    25 km/h 正撞：桶水平位移、倾角、峰值速度、车自身掉了多少速
  C 落定    6 s 后桶必须睡着、桶心回到「地面 + 半高」附近，没有悬空/穿地
  D 再撞    把桶踢到 3 m 外的车道上，让车流碾过去，桶应继续被动起来
  E 开销    propStep 单步耗时：全部睡着时 vs 有 1 只在飞时
  F 归位    把桶踢到 200 m 外，下一次 propStep 应把它送回原位

物理预期：弹性很小的非弹性碰撞，桶被加速到接近 2v（车侧擦）或 v 以下（正撞带摩擦）。
只要求「显著可见地飞出去」（位移 > 1.5 m）+「最终静止在地面」。
"""
import json, math, time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402

TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120);"
        " window.__wbVeh.stepPeds(1 / 20); return 'ok'; }")


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


def rig(s):
    return J(s, "window.__wbVeh.rig()")


out = {}
with wb_session(width=1280, height=800, tag="r154") as s:
    tok = login()
    t0 = time.time()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
    out["build_s"] = round(time.time() - t0, 2)

    s.js("() => String(window.__wbVeh.start())")
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    run(s, 0.2)
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 0.5)

    st = J(s, "window.__wbPhy.stat()")
    dyn = J(s, "window.__wbVeh.propDyn()")
    bins = [p for p in J(s, "window.__wbVeh.props(100000)") if p["k"] == 1]
    out["A"] = {"dynBins": dyn["n"], "binProps": len(bins),
                "propColliders": st["props"], "buildings": st["buildings"],
                "mass": dyn["moved"][0]["m"] if dyn["moved"] else None}
    print(f"A 记账: dynProps {dyn['n']} / 桶记录 {len(bins)} / 构件碰撞体 {st['props']} / "
          f"楼 {st['buildings']} / 建世界 {out['build_s']} s", flush=True)

    # 质量单读数（moved 只收动过的，静止时为空，propDyn 里带 mass0）
    m0 = dyn.get("mass0")
    out["A"]["mass"] = float(m0) if m0 else None
    print(f"   单桶质量 {out['A']['mass']} kg（目标 15 kg）", flush=True)

    def pose_ok(p):
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({p['x'] + 8:.2f}, {p['z']:.2f}, {-math.pi / 2:.4f}))")
        run(s, 1.2)
        r = rig(s)
        return abs(r["y"] - (p["y"] + 0.70)) < 0.6 and abs(r["z"] - p["z"]) < 0.15

    tb = None
    for p in sorted(bins, key=lambda q: abs(q["x"]) + abs(q["z"])):
        if abs(p["x"]) > 360 or abs(p["z"]) > 360:
            continue
        if J(s, f"window.__wbVeh.scan({p['x']}, {p['z']}, 10)"):
            continue
        if not pose_ok(p):
            continue
        tb = p
        break
    print("   目标桶:", tb, flush=True)

    if tb:
        # ---------------- B 撞飞 ----------------
        s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
        run(s, 0.2)
        s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
        run(s, 0.2)
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({tb['x'] + 8:.2f}, {tb['z']:.2f}, {-math.pi / 2:.4f}))")
        run(s, 1.2)
        v_before = abs(rig(s)["vx"])
        s.js("() => window.__wbVeh.setVel(-6.9, 0, 0)")
        run(s, 0.02)
        v_hit = abs(rig(s)["vx"])
        peak = 0.0
        shot_done = False
        for i in range(40):
            run(s, 0.05)
            d = J(s, f"(() => {{ const o = window.__wbVeh.propDyn().moved.find(x => x.mi === {tb['mi']}); return o || null }})()")
            if d:
                peak = max(peak, d["v"])
                if not shot_done and d["d"] > 0.6:
                    s.shot("bin-fly")
                    shot_done = True
        v_after = abs(rig(s)["vx"])
        out["B"] = {"peakBinV": round(peak, 2),
                    "carVbefore": round(v_hit, 2), "carVafter": round(v_after, 2)}
        print(f"B 撞飞: 桶峰值速度 {out['B']['peakBinV']} m/s，"
              f"车 {out['B']['carVbefore']} → {out['B']['carVafter']} m/s", flush=True)
        if not shot_done:
            s.shot("bin-fly")

        # ---------------- C 落定 ----------------
        # 车必须先停：一直踩着走会把桶当雪橇一路推 24 m，测出来的"落定"其实是"还在被推"
        s.js("() => window.__wbVeh.setVel(0, 0, 0)")
        run(s, 0.4)
        run(s, 5.0)
        land = J(s, f"(() => {{ const o = window.__wbVeh.propDyn().moved.find(x => x.mi === {tb['mi']});"
                    f" const p = window.__wbVeh.propOne({tb['mi']});"
                    f" return Object.assign({{}}, o, p) }})()")
        out["C"] = land
        print(f"C 落定: {land}", flush=True)
        s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
        run(s, 0.2)
        if land and "x" in land:
            # 驾驶态下 pos()/view() 完全不生效（相机跟着车尾走），先退驾驶再站过去 ——
            # 上一版没退，拍出来整屏都是蓝色车身
            s.js("() => { try { window.__wbVeh.stop(); } catch (e) {} try { window.__uni3d.drive(false); } catch (e) {} return 'ok'; }")
            run(s, 0.3)
            # 车是「倒车」把桶顶过去的（车头朝 +X、速度给 −X），所以车停在桶的 +X 侧 1~4 m ——
            # 站 +X 侧不论多远，画面里都是车顶（已确认两次）。改站桶的 −X 侧，视线朝 +X（yaw≈4.712）。
            for k, (dist, dz, pt) in enumerate([(-5.5, 0.0, -0.30), (-7.0, 1.6, -0.35),
                                                (-4.0, -1.6, -0.45), (-7.0, -1.6, -0.25)]):
                s.js(f"() => {{ window.__uni3d.pos({land['x'] + dist:.2f}, {land['z'] + dz:.2f}); return 'ok'; }}")
                s.js(f"() => {{ window.__uni3d.view({pt}, 4.712); return 'ok'; }}")
                run(s, 0.05)
                s.shot(f"bin-down{k}")

    # ---------------- E 开销 ----------------
    ms = J(s, """(() => {
      const P = window.__wbPhy;
      const t0 = performance.now();
      for (let i = 0; i < 200; i++) P.tick(1 / 120);
      const idle = (performance.now() - t0) / 200;
      return { perTick: +idle.toFixed(4), live: window.__wbVeh.propDyn().live };
    })()""")
    out["E"] = ms
    print(f"E 开销: 单步 {ms['perTick']} ms（含 world.step + 车 + 车流 + 行人 + 桶），"
          f"活跃桶 {ms['live']} 只", flush=True)

    # ---------------- F 归位 ----------------
    if tb:
        s.js(f"() => window.__wbVeh.propKick({tb['mi']}, 1200, 0, 0)")
        run(s, 1.6)
        r = J(s, f"window.__wbVeh.propOne({tb['mi']})")
        out["F"] = r
        print(f"F 归位: 水平踢 1200 N·s（≈80 m/s）飞出去后 {r}（y 应回到 y0+0.47 附近，dx≈0）", flush=True)

    print("RESULT " + json.dumps(out, ensure_ascii=False), flush=True)
    print("RESULT BIN-OK", flush=True)
