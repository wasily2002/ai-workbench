"""R151 取证：车流是不是真的进了物理世界（物理车不再从其身体里穿过）。

R150 之前：车流是 120~170 个 InstancedMesh 实例，位置由 stepTraffic 写矩阵，
物理世界里不存在 —— 物理车从它们身体里穿过去，一眼假。

R151：每辆视觉车配一个 kinematic 车身（cuboid 半宽 0.93 / 半高 0.62 / 半长 2.30），
位置每步由 stepTraffic 的结果同步；物理车撞上去被求解器挡住，被撞的车急停 2.5 s。

  A 建立   trf().n 是否等于车流实例数；车流在物理世界里有没有 collider
  B 追尾   物理车以目标车 v0+10 追尾一辆真实车流车，看最终间距 / 是否穿过 / 目标是否急停
  C 静止   物理车停在车道上，车流车是否照样绕/停（让玩家规则未失效，避免这一轮把旧行为改坏）
  D 开销   170 辆次 kinematic 同步的每步耗时

城区路面有路缘/箱子/树，直线动力学不能在这里做（R150 已踩），所以本轮只测
"碰不碰"—— 判据是距离与相对坐标符号，不依赖干净的动力学。
"""
import json, math, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session

TICK = "() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120); return 'ok'; }"


def run(s, sec):
    for _ in range(int(round(sec / 0.05))):
        s.js(TICK)


def rig(s):
    return json.loads(s.js("() => JSON.stringify(window.__wbVeh.rig())"))


def traffic(s, r=200):
    return json.loads(s.js(f"() => JSON.stringify(window.__wbVeh.traffic({r}))"))


def trf(s):
    return json.loads(s.js("() => JSON.stringify(window.__wbVeh.trf())"))


def clear(s):
    s.js("() => { window.__uni3d.keys.clear(); return 'ok'; }")


out = {}
with wb_session(width=900, height=620, tag="r151") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
    s.js("() => String(window.__wbVeh.start())")
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 0.6)
    clear(s)

    # ---- A 建立 -------------------------------------------------------
    a = trf(s)
    out["A"] = a
    print("A 车流刚体:", json.dumps(a, ensure_ascii=False), flush=True)

    # 选一辆干净路段上的车流车：它周围 22 m 内没有建筑
    cars = traffic(s, 240)
    print(f"   附近车流 {len(cars)} 辆", flush=True)
    tgt = None
    for c in cars:
        if abs(c["x"]) > 400 or abs(c["z"]) > 400:
            continue
        bl = json.loads(s.js(f"() => JSON.stringify(window.__wbVeh.scan({c['x']}, {c['z']}, 22))"))
        if bl:
            continue
        tgt = c
        break
    if not tgt:
        print("RESULT TRF-FAIL no-clean-target", flush=True)
        sys.exit(1)
    print("   目标车:", tgt, flush=True)
    out["target"] = tgt

    # ---- B 追尾 -------------------------------------------------------
    # 车头朝 -Z 时 yaw=0（car 的建模口径），朝 +Z 是 π
    d = 1 if tgt["dir"] > 0 else -1
    bx, bz = tgt["x"], tgt["z"] - d * 15.0
    yaw = 0 if d < 0 else math.pi
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({bx:.2f}, {bz:.2f}, {yaw:.4f}))")
    run(s, 0.3)
    # 给一个比车流快 10 m/s 的速度追上去（不用油门：追尾测的是"碰得到、挡得住"）
    s.js(f"() => window.__wbVeh.setVel(0, 0, {d * (tgt['v'] + 10):.2f})")
    ti = tgt["idx"]
    track, minGap, crossed = [], 99.0, False
    for i in range(80):                      # 4 s
        run(s, 0.05)
        r = rig(s)
        same = [c for c in traffic(s, 240) if c["idx"] == ti]
        if not same:
            continue
        c0 = same[0]
        gap = math.hypot(c0["x"] - r["x"], c0["z"] - r["z"])
        minGap = min(minGap, gap)
        # 越过 = 物理车沿行进方向跑到了目标车中心前面 -> 穿模
        if (r["z"] - c0["z"]) * d > 1.0:
            crossed = True
        track.append({"t": round((i + 1) * 0.05, 2), "v": round(-rig(s)["vz"] * d, 2),
                      "gap": round(gap, 2), "hit": c0["hit"]})
    out["B"] = {"minGap": round(minGap, 2), "crossed": crossed, "track": track[-16:]}
    out["B"]["hit_seen"] = any(t["hit"] > 0 for t in track)
    print(f"B 追尾: 最小间距 {minGap:.2f} m（两车半长和 4.45 / 半长+半宽 3.08）"
          f"，穿过={crossed}，目标急停={out['B']['hit_seen']}", flush=True)

    # ---- C 静止在车道上，车流是否照样减速（旧行为没被改坏）------------
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({tgt['x']:.2f}, {tgt['z'] + d * 30:.2f}, 0))")
    s.js("() => window.__wbVeh.setVel(0, 0, 0)")
    run(s, 2.0)
    near = [c for c in traffic(s, 120) if abs(c["x"] - tgt["x"]) < 1.0]
    stopped = [c for c in near if c["v"] < 1.0]
    out["C"] = {"near": len(near), "stopped": len(stopped),
                "v": [c["v"] for c in near][:8]}
    print(f"C 让行: 同车道 {len(near)} 辆，其中停下 {len(stopped)} 辆，速度 {out['C']['v']}", flush=True)

    # ---- D 同步开销 ---------------------------------------------------
    ms = json.loads(s.js("""() => {
      const t0 = performance.now();
      for (let k = 0; k < 120; k++) { window.__wbVeh.trfSync(); }
      const t1 = performance.now();
      return JSON.stringify({ perSync: +((t1 - t0) / 120).toFixed(3), n: window.__wbVeh.trf().n });
    }"""))
    out["D"] = ms
    print(f"D 开销: {ms['n']} 辆 kinematic，单步同步 {ms['perSync']:.3f} ms", flush=True)

    # ---- 截图：产品路径（真的按 F 上车）------------------------------
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({tgt['x']:.2f}, {tgt['z'] - d * 12:.2f}, {yaw:.4f}))")
    s.js(f"() => window.__wbVeh.setVel(0, 0, {d * 8:.2f})")
    run(s, 0.5)
    s.js(f"() => window.__wbVeh.setVel(0, 0, {d * 6:.2f})")
    run(s, 0.3)
    s.shot("trf")
    out["shot"] = "r151-trf"

    print("RESULT " + json.dumps(out, ensure_ascii=False), flush=True)
    print("RESULT TRF-OK", flush=True)
