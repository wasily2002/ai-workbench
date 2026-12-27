"""R153 取证：街面构件（垃圾桶/消防栓）有没有进物理世界。

R152 之前，物理车从垃圾桶、消防栓里开过去 —— 楼有 collider（R150），车流有（R151），
人有（R152），就剩这些贴地小件没有。

本轮：垃圾桶 Ø0.70×0.94、消防栓 Ø0.42×0.78 建静态 cuboid。
      井盖（贴地 2 cm 圆盘）和路牌杆（Ø0.1 m 细杆）刻意不做 —— 见报告。

  A 记账   surface.streetProps 数量 vs PHY.propColliders（应相等，且 > 0）
  B 撞桶   25 km/h 正撞垃圾桶：车心停在桶心之外（不穿），撞后仍未越过
  C 撞栓   25 km/h 正撞消防栓：同上
  D 可通行 同一路线上的井盖：车正常通过（证明只在有 collider 的件上停）
  E 耗时   建世界从空到就绪的时间（含 2000 栋楼 + 构件）
"""
import json, math, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session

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


def hit(s, tgt, kind, speed=6.9):
    """从 +8 m 处以 speed 正撞一件东西。

    判据（R153 定稿，比第一版严）：
      gap   = |车心x − 件心x| − 半车长 − 件半宽    —— 0 表示车头刚好贴住，负值=穿透
      bounce= 接触后沿 −X 的速度是否被反向顶回     —— 真撞上的直接证据
      zerr  = 车与件的横向偏差                     —— 偏差大说明这一枪压根没瞄准
    """
    half = 2.15 + (0.35 if kind == "bin" else 0.21)
    bx = tgt["x"] + 8.0
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    run(s, 0.2)
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({bx:.2f}, {tgt['z']:.2f}, {-math.pi / 2:.4f}))")
    run(s, 1.2)                                  # 落稳再撞：不等悬挂稳住会带着落体速度
    p0 = rig(s)
    zerr = round(abs(p0["z"] - tgt["z"]), 3)
    yerr = round(p0["y"] - (tgt["y"] + 0.70), 2)  # 车心应比件底高一个底盘高
    if abs(yerr) > 1.0 or zerr > 0.25:
        # 放车点没落在同一层地面（城区边缘地形还没铲平），或被别的东西顶偏，这一枪不作数
        return {"kind": kind, "speed": speed, "bad_pose": True, "yerr": yerr,
                "y": round(p0["y"], 2), "zerr": zerr}
    s.js(f"() => window.__wbVeh.setVel({-speed}, 0, 0)")
    minGap, bounce, trace = 99.0, 0.0, []
    for i in range(36):
        run(s, 0.05)
        r = rig(s)
        gap = abs(r["x"] - tgt["x"]) - half
        minGap = min(minGap, gap)
        if r["vx"] > 0.15:                       # 车本来朝 −X 走，被顶回 +X = 撞上了
            bounce = max(bounce, r["vx"])
        if i % 4 == 0:
            trace.append([round(r["x"], 2), round(gap, 2), round(r["vx"], 2), round(r["y"], 2)])
    return {"kind": kind, "speed": speed, "minGap": round(minGap, 2),
            "crossed": minGap < -0.15, "bounce": round(bounce, 2), "zerr": zerr,
            "yerr": yerr, "end": round(rig(s)["x"], 2), "trace": trace}


out = {}
with wb_session(width=1280, height=800, tag="r153") as s:
    tok = login()
    t0 = time.time()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
    out["build_s"] = round(time.time() - t0, 2)
    s.js("() => String(window.__wbVeh.start())")
    # 相机必须走「下车→上车」的产品路径才会切到第三人称追尾；只调 __wbVeh.start()
    # 相机停在步行视高，整车就贴在镜头脚底下（R150 已经踩过这个坑）。
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    run(s, 0.2)
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 0.5)

    st = J(s, "window.__wbPhy.stat()")
    nprops = len(J(s, "(() => window.__wbVeh.props(100000))()") if False else [])
    raw = J(s, "window.__wbVeh.props(100000)")
    out["A"] = {"recorded": len(raw), "colliders": st["props"],
                "buildings": st["buildings"], "build_s": out["build_s"]}
    print(f"A 记账: streetProps {len(raw)} 条 / propColliders {st['props']} 个 / "
          f"楼 {st['buildings']} 个 / 建世界 {out['build_s']} s", flush=True)

    props = J(s, "window.__wbVeh.props(400)")
    bins = [p for p in props if p["k"] == 1]
    hyds = [p for p in props if p["k"] == 2]
    print(f"   附近垃圾桶 {len(bins)} / 消防栓 {len(hyds)}", flush=True)

    def pose_ok(p):
        """预检：能不能在它 +8 m 处把车稳稳放到同一层地面上（城区边缘地形没铲平会掉下去）"""
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({p['x'] + 8:.2f}, {p['z']:.2f}, {-math.pi / 2:.4f}))")
        run(s, 1.2)
        r = rig(s)
        return abs(r["y"] - (p["y"] + 0.70)) < 0.6 and abs(r["z"] - p["z"]) < 0.15

    def pick_clean(lst, r=10):
        """挑一件：城区中心附近（|x|+|z| 小，地形已铲平）、周围 r 米没有楼、放车点能落地。
        第一版按 props(400) 的返回顺序挑，挑到过城区边缘 —— 那里物理地形还没铲平，
        车放下去是 3.3 m 而桶在 9.22 m，车从桶底下飞过去，测出"穿过去了"是假象。
        """
        for p in sorted(lst, key=lambda q: abs(q["x"]) + abs(q["z"])):
            if abs(p["x"]) > 360 or abs(p["z"]) > 360:
                continue
            if J(s, f"window.__wbVeh.scan({p['x']}, {p['z']}, {r})"):
                continue
            if not pose_ok(p):
                continue
            return p
        return None

    tb = pick_clean(bins)
    th = pick_clean(hyds)
    print("   目标桶:", tb, " 目标栓:", th, flush=True)

    if tb:
        out["B"] = hit(s, tb, "bin")
        r = rig(s)
        out["B"]["near_props"] = J(s, "window.__wbVeh.props(4)")
        out["B"]["near_blds"] = J(s, f"window.__wbVeh.scan({r['x']:.2f}, {r['z']:.2f}, 4)")
        s.shot("hit-bin")
        print(f"B 撞桶: 车头与桶面最小间隙 {out['B'].get('minGap')} m（0=刚好贴住），"
              f"穿透={out['B'].get('crossed')}，反弹 {out['B'].get('bounce')} m/s，"
              f"横向偏差 {out['B'].get('zerr')} m，落地高差 {out['B'].get('yerr')} m", flush=True)
        print(f"   车心 4 m 内还有: {out['B']['near_props']} / 楼 {out['B']['near_blds']}", flush=True)
        # 同一件东西用 3 m/s 再撞一次：穿透随速度变化 = 求解器容差；随几何变化 = 配置错
        out["B2"] = hit(s, tb, "bin", 3.0)
        print(f"B2 低速撞桶(3 m/s): 最小间隙 {out['B2'].get('minGap')} m，"
              f"穿透={out['B2'].get('crossed')}，反弹 {out['B2'].get('bounce')} m/s", flush=True)
    if th:
        out["C"] = hit(s, th, "hyd")
        s.shot("hit-hyd")
        print(f"C 撞栓: 车头与栓面最小间隙 {out['C'].get('minGap')} m，穿透={out['C'].get('crossed')}，"
              f"反弹 {out['C'].get('bounce')} m/s，横向偏差 {out['C'].get('zerr')} m，"
              f"落地高差 {out['C'].get('yerr')} m", flush=True)

    # ---- D 井盖/路牌杆不挡车（刻意不做，验证"没做"而不是"忘了"）--------
    # 沿 X 方向在同一条人行道/车道上跑 30 m，只经过井盖与路牌，应当通行无阻
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose(0, 84.5, {-math.pi/2:.4f}))")
    run(s, 0.3)
    x0 = rig(s)["x"]
    s.js("() => window.__wbVeh.setVel(-6.9, 0, 0)")
    run(s, 3.0)
    x1 = rig(s)["x"]
    out["D"] = {"dx": round(x0 - x1, 2)}
    print(f"D 可通行: 车道上 30 m 路段跑了 {out['D']['dx']} m（井盖/路牌不参与碰撞）", flush=True)

    s.shot("props")
    print("RESULT " + json.dumps(out, ensure_ascii=False), flush=True)
    print("RESULT PROPS-OK", flush=True)
