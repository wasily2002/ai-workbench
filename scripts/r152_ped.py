"""R152 取证：行人是不是真的进了物理世界（撞人不再从人身上穿过去）。

行人 330~460 个，全建刚体不现实：只给物理车 26 m 内最近的 32 个人配 kinematic 胶囊。
撞上那一刻人切 dynamic 被撞飞，1.4 s 后切回 kinematic 回人行道。

  A 池      pdr().n 是否为 32；绑定了几个
  B 撞人    25 km/h 撞上一个人：hits+1、那人 down=true、被撞飞
  C 飞行    撞飞期间人的高度/位移（对照 v=6.9 m/s、上抛 2.2 m/s）
  D 复位    1.6 s 后人回到人行道（y ≈ 人行道面），down=false
  E 开销    pdrSync 单步耗时
"""
import json, math, sys
from pathlib import Path
sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session

# 一步 = 6 个物理子步 + 1 帧行人视觉（headless 里 rAF 被节流，必须手动推）
TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120);"
        " window.__wbVeh.stepPeds(1 / 20); return 'ok'; }")


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


out = {}
with wb_session(width=900, height=620, tag="r152") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
    s.js("() => String(window.__wbVeh.start())")
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 1.5)                     # 让 stepPeds 把 px/pz 写满

    # ---- A 池 ---------------------------------------------------------
    run(s, 0.5)
    a = J(s, "window.__wbVeh.pdr()")
    out["A"] = a
    print("A 行人池:", json.dumps(a, ensure_ascii=False), flush=True)

    # 找一个人，周围 20 m 内无楼（不让人被撞进墙里）
    peds = J(s, "window.__wbVeh.peds(60)")
    print(f"   附近行人 {len(peds)} 人", flush=True)
    tgt = None
    for p in peds:
        if abs(p["x"]) > 380 or abs(p["z"]) > 380:
            continue
        bl = J(s, f"window.__wbVeh.scan({p['x']}, {p['z']}, 14)")
        if bl:
            continue
        tgt = p
        break
    if not tgt:
        print("RESULT PED-FAIL no-clean-target", flush=True)
        sys.exit(1)
    print("   目标行人:", tgt, flush=True)
    out["target"] = tgt

    # ---- B 撞人：从人后方 7 m 沿街冲上去 ------------------------------
    # 行人沿 Z 走时车头朝 +Z 是 π；沿 X 走时朝 +X 是 -π/2
    if tgt["alongZ"]:
        bx, bz, yaw = tgt["x"], tgt["z"] - 7.0, math.pi
        vx, vz = 0.0, 6.9
    else:
        bx, bz, yaw = tgt["x"] - 7.0, tgt["z"], -math.pi / 2
        vx, vz = 6.9, 0.0
    s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({bx:.2f}, {bz:.2f}, {yaw:.4f}))")
    run(s, 0.4)
    s.js(f"() => window.__wbVeh.setVel({vx}, 0, {vz})")
    pi = tgt["idx"]
    hits0 = J(s, "window.__wbVeh.pdr()")["hits"]
    contact, hit_at, trace, stopped = None, None, [], False
    start = None
    for i in range(60):                       # 3 s（撞上后立刻停车，避免二次/三次接触）
        run(s, 0.05)
        cur = [p for p in J(s, "window.__wbVeh.peds(160)") if p["idx"] == pi]
        pdr = J(s, "window.__wbVeh.pdr()")
        c = cur[0] if cur else None
        if c and start is None:
            start = {"x": c["x"], "z": c["z"], "y": c["y"]}
        if c and c["down"] and contact is None:
            contact = {"t": round((i + 1) * 0.05, 2), "x": c["x"], "z": c["z"], "y": c["y"]}
            hit_at = i
        if c:
            fly = [f for f in pdr["fly"] if f["pi"] == pi]
            trace.append({"t": round((i + 1) * 0.05, 2), "x": c["x"], "z": c["z"],
                          "y": c["y"], "down": c["down"],
                          "bodyY": fly[0]["y"] if fly else None})
        if hit_at is not None and not stopped:
            # 撞上就把车停住并挪开：否则它 6.9 m/s 一路顶人，测出来是"被车推着走"不是"被撞飞"
            s.js(f"() => window.__wbVeh.setVel(0, 0, 0)")
            s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({bx - vx * 3:.2f}, {bz - vz * 3:.2f}, {yaw:.4f}))")
            stopped = True
        if i % 6 == 0 and c:
            print(f"   t={round((i+1)*0.05,2):.2f} hits={pdr['hits']} down={c['down']} "
                  f"x={c['x']} y={c['y']} bodyY={trace[-1]['bodyY']}", flush=True)
    hits1 = J(s, "window.__wbVeh.pdr()")["hits"]
    out["B"] = {"hits_before": hits0, "hits_after": hits1, "contact": contact}
    fwd = [t for t in trace if t["bodyY"] is not None]
    peak = max((t["bodyY"] for t in fwd), default=None)
    out["C"] = {"start": start, "peakBodyY": peak,
                "disp": None if not start or not trace else
                round(math.hypot(trace[-1]["x"] - start["x"], trace[-1]["z"] - start["z"]), 2)}
    print(f"B 撞人: hits {hits0} → {hits1}，接触 {contact}", flush=True)
    if peak is not None:
        print(f"C 飞行: 胶囊中心最高 {peak} m（站立时 {round(tgt['y'] + 0.87, 2)} m），"
              f"水平位移 {out['C']['disp']} m", flush=True)

    # ---- D 复位 -------------------------------------------------------
    run(s, 2.2)
    pdr = J(s, "window.__wbVeh.pdr()")
    cur = [p for p in J(s, "window.__wbVeh.peds(160)") if p["idx"] == pi]
    out["D"] = {"pdr": pdr, "ped": cur[0] if cur else None}
    print(f"D 复位: down={cur[0]['down'] if cur else '?'} y={cur[0]['y'] if cur else '?'} "
          f"flying={pdr['flying']}", flush=True)

    # ---- E 开销 -------------------------------------------------------
    ms = J(s, """(() => {
      const t0 = performance.now();
      for (let k = 0; k < 200; k++) window.__wbVeh.pdrSync();
      return { perSync: +((performance.now() - t0) / 200).toFixed(4),
               bound: window.__wbVeh.pdr().bound };
    })()""")
    out["E"] = ms
    print(f"E 开销: {ms['bound']} 个绑定，单步同步 {ms['perSync']:.4f} ms", flush=True)

    s.shot("ped")

    # ---- 产品路径截图：真的按 F 上车，30 km/h 从人行道上撞过去 ----------
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    run(s, 0.2)
    # 找一个人多的地方（换一个没被撞过的目标）
    peds2 = J(s, "window.__wbVeh.peds(80)")
    p2 = None
    for p in peds2:
        if p["down"]:
            continue
        bl = J(s, f"window.__wbVeh.scan({p['x']}, {p['z']}, 12)")
        if bl:
            continue
        p2 = p
        break
    if p2:
        if p2["alongZ"]:
            bx, bz, yaw = p2["x"], p2["z"] - 9.0, math.pi
            vx, vz = 0.0, 8.3
        else:
            bx, bz, yaw = p2["x"] - 9.0, p2["z"], -math.pi / 2
            vx, vz = 8.3, 0.0
        s.js(f"() => JSON.stringify(window.__wbVeh.groundPose({bx:.2f}, {bz:.2f}, {yaw:.4f}))")
        run(s, 0.4)
        s.js(f"() => window.__wbVeh.setVel({vx}, 0, {vz})")
        # 撞上的那一刻停帧：人正在飞、车头还贴着他
        for i in range(14):
            run(s, 0.05)
            if J(s, "window.__wbVeh.pdr()")["flying"] > 0:
                run(s, 0.15)
                break
        out["shot_flying"] = J(s, "window.__wbVeh.pdr()")["flying"]
        s.shot("ped-hit")
        # 下车走近看倒地的人（人躺 3.2 s 才爬起，够看）
        s.js("() => window.__wbVeh.setVel(0, 0, 0)")
        s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
        run(s, 0.1)
        s.js(f"() => {{ window.__uni3d.pos({p2['x'] + 0.6:.2f}, {p2['z'] + 4.0:.2f}); return 'ok'; }}")
        # 四朝向各截一张：headless 里没有目视反馈，朝哪边只能靠穷举
        for k, yw in enumerate([0.0, 1.571, 3.142, -1.571]):
            s.js(f"() => {{ window.__uni3d.view(-0.42, {yw}); return 'ok'; }}")
            run(s, 0.05)
            s.shot(f"ped-down{k}")
        out["shot_down"] = J(s, "window.__wbVeh.pdr()")

    print("RESULT " + json.dumps(out, ensure_ascii=False), flush=True)
    print("RESULT PED-OK", flush=True)
