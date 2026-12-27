"""R150 取证：车是不是真的接上了 Rapier 的悬挂/轮胎模型。

全部对照都用后端 physics_constants 的真值，且测量在离城区 600 m 的空中平板上做
（城区路面有路缘/箱子/树，任何 15 m 以上的直线测量都会撞上，之前三次标定都被它污染）。

  A 静置   四轮着地 / 悬挂压缩量 / 车身高度
  B 加速   起步加速度 vs F/m；随速衰减；极速
  C 制动   v=15 停距 vs v²/(2μg)
  D 侧向   v=12 满舵，a_lat = v·ω 是否被 μg 卡住；R_steer（纯几何）vs R_meas
  E 低重力 g=3.721：同 bmax/μ 下制动距离 vs v²/(2μg)
  F 撞墙   18 m/s 撞 12 m 高的墙，判"停住 / 穿墙 / 弹回"
"""
import json, math, sys
from pathlib import Path
sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session

TICK = "() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120); return 'ok'; }"
G = 9.80665
MU = 0.72                     # 后端 rubber_asphalt_dry.muk


def run(s, sec):
    for _ in range(int(round(sec / 0.05))):
        s.js(TICK)


def rig(s):
    return json.loads(s.js("() => JSON.stringify(window.__wbVeh.rig())"))


def car(s):
    return json.loads(s.js("() => JSON.stringify(window.__uni3d.car())"))


def stat(s):
    return json.loads(s.js("() => JSON.stringify(window.__wbVeh.stat())"))


def clear(s):
    s.js("() => { window.__uni3d.keys.clear(); return 'ok'; }")


def press(s, *ks):
    body = ''.join(f"window.__uni3d.keys.add('{k}'); " for k in ks)
    s.js("() => { window.__uni3d.keys.clear(); " + body + " return 'ok'; }")


out = {}
with wb_session(width=900, height=620, tag="r150") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
    out["car0"] = car(s)
    s.js("() => String(window.__wbVeh.start())")
    pad = json.loads(s.js("() => JSON.stringify(window.__wbVeh.platform())"))
    out["pad"] = pad
    print("pad:", pad, flush=True)
    clear(s)

    # ---- A 静置 -------------------------------------------------------
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 1.5)
    a = stat(s)
    out["A"] = a
    print("A 静置:", json.dumps(a, ensure_ascii=False), flush=True)

    # ---- B 加速 -------------------------------------------------------
    s.js("() => window.__wbVeh.setSlip(0.72)")
    s.js("() => window.__wbVeh.setBrake(17)")
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 0.2)
    press(s, 'up')
    tb = []
    for i in range(60):                      # 6 s，每 0.1 s 一点
        run(s, 0.1)
        tb.append([round((i + 1) * 0.1, 1), round(-rig(s)["vz"], 2)])
    clear(s)
    out["B"] = tb
    a1 = tb[9][1] / 1.0
    out["B_a"] = {"a_1s": round(a1, 2), "vmax_6s": tb[-1][1]}
    print(f"B 加速: a(0–1s)={a1:.2f} m/s²（F/m=3600×2/1200=6.0），v(6s)={tb[-1][1]}", flush=True)

    # ---- C 制动 -------------------------------------------------------
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 0.2)
    s.js("() => window.__wbVeh.setVel(0, 0, -15)")
    press(s, 'down')
    z0 = rig(s)["z"]
    t, distC = 0.0, None
    while t < 8.0:
        run(s, 0.1)
        t += 0.1
        r = rig(s)
        if abs(r["vz"]) < 0.06:
            distC = z0 - r["z"]
            break
    clear(s)
    th = 15 ** 2 / (2 * MU * G)
    out["C"] = {"dist": round(distC, 2), "t": round(t, 2), "theory": round(th, 2)}
    print(f"C 制动: 15 m/s 停距 {distC:.2f} m，理论 v²/(2μg)={th:.2f} m，误差 {(distC/th-1)*100:+.1f}%", flush=True)

    # ---- D 侧向 -------------------------------------------------------
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 0.2)
    s.js("() => window.__wbVeh.setVel(0, 0, -12)")
    y0 = car(s)["yaw"]
    press(s, 'up', 'left')
    run(s, 2.0)
    st = stat(s)
    c1 = car(s)
    clear(s)
    dy = c1["yaw"] - y0
    while dy > math.pi: dy -= 2 * math.pi
    while dy < -math.pi: dy += 2 * math.pi
    vD = abs(c1["v"])
    w = abs(dy) / 2.0
    steer = st["wheels"][0]["steer"] if st.get("wheels") else None
    out["D"] = {"v": round(vD, 2), "steer": steer, "w": round(w, 3),
                "a_lat": round(vD * w, 2), "a_lat_g": round(vD * w / G, 2),
                "R_meas": round(vD / max(1e-6, w), 1),
                "R_steer": round(2.9 / math.tan(abs(steer)), 1) if steer else None,
                "limit_g": MU}
    print("D 侧向:", json.dumps(out["D"], ensure_ascii=False), flush=True)

    # ---- E 低重力（火星 g）--------------------------------------------
    s.js(f"() => String(window.__wbPhy.setG({3.721}))")
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 0.5)
    s.js("() => window.__wbVeh.setVel(0, 0, -15)")
    press(s, 'down')
    z0 = rig(s)["z"]
    t, distE = 0.0, None
    while t < 12.0:
        run(s, 0.1)
        t += 0.1
        r = rig(s)
        if abs(r["vz"]) < 0.06:
            distE = z0 - r["z"]
            break
    clear(s)
    thE = 15 ** 2 / (2 * MU * 3.721)
    out["E"] = {"dist": round(distE, 2) if distE else None, "theory": round(thE, 2), "g": 3.721}
    print(f"E 低重力: g=3.721 停距 {distE} m，理论 {thE:.2f} m", flush=True)
    s.js(f"() => String(window.__wbPhy.setG({G}))")

    # ---- F 撞墙 -------------------------------------------------------
    s.js("() => window.__wbVeh.padPose(600, 640, 0)")
    run(s, 0.3)
    press(s, 'up')
    run(s, 5.0)                     # 加速到接近极速，跑 ~100 m
    vHit = -rig(s)["vz"]
    run(s, 6.0)                     # 继续顶着
    clear(s)
    r = rig(s)
    wallZ = pad["wallZ"] + 0.5      # 墙正面
    out["F"] = {"vHit": round(vHit, 2), "carZ": round(r["z"], 2), "wallFaceZ": wallZ,
                "through": bool(r["z"] < wallZ - 2.0),
                "vAfter": round(-r["vz"], 2)}
    print("F 撞墙:", json.dumps(out["F"], ensure_ascii=False), flush=True)

    # ---- 产品路径：回城里正常开车截图 --------------------------------
    # 必须走 __uni3d.drive(true)（= 按 F 上车）才是真实第三人称；只调 __wbVeh.start()
    # 时 surface.driving 还是 false，相机会停在步行视高上，整车就在镜头脚下（看不见）
    s.js("() => { window.__wbVeh.stop(); window.__wbVeh.place(0, 95, 0); return 'ok'; }")
    s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
    print("drive:", json.dumps(json.loads(s.js("() => JSON.stringify(window.__wbVeh.dbg())")), ensure_ascii=False), flush=True)
    press(s, 'up')
    run(s, 2.6)
    s.shot("r150-drive.png")
    out["dbgDrive"] = json.loads(s.js("() => JSON.stringify(window.__wbVeh.dbg())"))
    press(s, 'up', 'left')
    run(s, 1.0)
    s.shot("r150-turn.png")
    out["dbgTurn"] = json.loads(s.js("() => JSON.stringify(window.__wbVeh.dbg())"))
    clear(s)
    out["carEnd"] = car(s)
    Path(r"D:\wbshots\r150_a.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("RESULT VEH-OK", flush=True)
