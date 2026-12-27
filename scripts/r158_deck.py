"""R158 取证：车轮到底贴没贴住沥青面。

用户报「车轮子都跑地面下边去了」。根因：城区铺装（路面/人行道/标线）是独立一层 mesh，
R107 把沥青抬到 cityY+0.34，而车流 / 停放车 / 物理地面还按 R105 的 cityY+0.02 放，
整车埋进路面 0.32 m —— 轮胎整个看不见。

本脚本量四件事：
  A 真值  场景里 PlaneGeometry 实例网格的 y（路面 / 人行道 / 标线各在哪一层）
  B 对齐  __wbVeh.decks()：车流的 gy、停放车的落位 y，与 deckY 的差
  C 判据  |gy − deck| ≤ 1 mm；停放车 y == deckY；deckNS/deckEW 落在那两组路面 y 上
  D 截图  站到一辆停放车的侧后方，看四个轮子是否压在地面上
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402

TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120);"
        " window.__wbVeh.stepPeds(1 / 20); return 'ok'; }")
ROAD_STEP = 120.0


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


out = {"ok": False}
with wb_session(width=1280, height=800, tag="r158") as s:
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 90000)
    run(s, 0.8)

    # ---------- A：铺装层真值 ----------
    planes = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const out = [];
      S.traverse(o => {
        if (!o.isInstancedMesh) return;
        const g = o.geometry;
        if (!g || g.type !== 'PlaneGeometry') return;
        const a = o.instanceMatrix.array;
        for (let i = 0; i < o.count; i++) out.push({ n: 1, y: +a[i * 16 + 13].toFixed(3) });
      });
      return out;
    })()""")
    m = {}
    for p in planes:
        m[p["y"]] = m.get(p["y"], 0) + p["n"]
    layers = sorted([{"y": y, "n": n} for y, n in m.items()], key=lambda o: o["y"])
    print("A 铺装层（实例数 y）:", json.dumps(layers), flush=True)

    # ---------- B：车/人落在哪 ----------
    d = J(s, "window.__wbVeh.decks()")
    print("B decks:", json.dumps({k: d[k] for k in
                                 ("cityY", "step", "deckNS", "deckEW", "deckWalk", "terrain", "carR", "parkedN")},
                                ensure_ascii=False), flush=True)
    print("   车流前 8 辆:", json.dumps(d["cars"], ensure_ascii=False), flush=True)
    print("   停放车 20 辆样本:", json.dumps(d["parked"][:20], ensure_ascii=False), flush=True)

    badCar = [c for c in d["cars"] if abs(c["gy"] - c["deck"]) > 0.001]
    badPark = [p for p in d["parked"] if abs(p["y"] - d["deckEW"]) > 0.001
               and abs(p["y"] - d["deckNS"]) > 0.001]    # 路面真值必须能在场景层里找到（不是凭常数猜的）
    ys = set(p["y"] for p in layers)
    hitNS = any(abs(d["deckNS"] - y) < 0.002 for y in ys)
    hitEW = any(abs(d["deckEW"] - y) < 0.002 for y in ys)
    print("C 判据: 车流越界 %d / 停放车越界 %d / NS 命中路面层=%s / EW 命中=%s"
          % (len(badCar), len(badPark), hitNS, hitEW), flush=True)

    # ---------- E：轮胎几何验证（轮底 = 轮心 y − 轮胎半径，是否落在路面层上） ----------
    # 容差 5 cm：路口处东西向路面比南北向高 4 cm（防叠层 z-fighting），一辆车横跨路口时
    # 前后轮各自的脚下层本来就差这 4 cm，不是 bug。
    # 只认「实例数 = 4 × 车辆数」且直径 ≈ 2·CAR_R 的那几组 InstancedMesh（轮胎/轮辋/轮心），
    # 否则街灯、树、长椅这些 count%4==0 的实例网格会一起被算进来。
    tyres = J(s, """(() => {
      const V = window.__wbVeh.decks();
      const want = [4 * V.trafficN, 4 * V.parkedN];
      const S = window.__uni3d.surfScene();
      const out = [];
      S.traverse(o => {
        if (!o.isInstancedMesh) return;
        const g = o.geometry;
        if (!g || want.indexOf(o.count) < 0) return;
        g.computeBoundingBox();
        const bb = g.boundingBox;
        if (!bb) return;
        const h = bb.max.y - bb.min.y;
        if (h < 0.6 || h > 0.78) return;            // 轮胎直径 ≈ 2 × CAR_R
        const a = o.instanceMatrix.array;
        let lo = 1e9, hi = -1e9, bad = 0;
        for (let i = 0; i < o.count; i++) {
          const x = a[i * 16 + 12], z = a[i * 16 + 14];
          const y = a[i * 16 + 13] - h / 2;         // 轮底
          if (y < lo) lo = y;
          if (y > hi) hi = y;
          if (Math.abs(y - window.__wbVeh.deckAt(x, z)) > 0.05) bad++;
        }
        out.push({ n: o.count, d: +h.toFixed(3), bottomMin: +lo.toFixed(3),
                   bottomMax: +hi.toFixed(3), bad: bad });
      });
      return out;
    })()""")
    print("E 轮胎层:", json.dumps(tyres), flush=True)
    road = (d["deckNS"], d["deckEW"])
    sink = [t for t in tyres if t["bad"] > 0]
    float_ = [t for t in tyres if t["bottomMin"] > max(road) + 0.05]
    print("E 判据: 轮底偏离路面 >5cm 的组 %d / 悬空 >5cm 的组 %d"
          % (len(sink), len(float_)), flush=True)

    # ---------- D：截图（停放车侧后方看轮子；两张：中距侧视 + 近距 3/4 低机位） ----------
    parked = [p for p in d["parked"] if 40 < math.hypot(p["x"], p["z"]) < 400]
    parked.sort(key=lambda p: math.hypot(p["x"], p["z"]))
    cam = None
    if parked:
        p = parked[0]
        dx = p["x"] - round(p["x"] / ROAD_STEP) * ROAD_STEP
        dz = p["z"] - round(p["z"] / ROAD_STEP) * ROAD_STEP
        # 停放车的偏移量沿「垂直于路」的方向、只有 6.15 m；哪个坐标的余量落在路面半宽内，
        # 哪个就是偏移轴，另一个坐标是车长方向（沿路）。站到偏移方向上去才是正侧视。
        if abs(dz) < 7.0:
            across_axis = "z"
            across = 1 if dz > 0 else -1
        elif abs(dx) < 7.0:
            across_axis = "x"
            across = 1 if dx > 0 else -1
        else:
            across_axis, across = "z", 1

        def spot(dist, along, pitch):
            if across_axis == "z":
                return (p["x"] + along, p["z"] + across * dist, pitch)
            return (p["x"] + across * dist, p["z"] + along, pitch)

        cam = {"car": p}
        for name, (dist, along, pitch) in (("deck", (7.0, 0.0, -0.08)),
                                           ("deck2", (4.6, 1.6, -0.06))):
            px, pz, pt = spot(dist, along, pitch)
            yaw = math.atan2(-(p["x"] - px), -(p["z"] - pz))
            cam[name] = {"px": round(px, 2), "pz": round(pz, 2), "yaw": round(yaw, 3)}

            def place():
                return s.js("""(() => {
                  const U = window.__uni3d;
                  if (U.driving()) U.drive(false);
                  U.pos(%f, %f);
                  U.view(%f, %f);
                  return 'ok';
                })()""" % (px, pz, pt, yaw))

            place()
            for _ in range(6):
                s.page.wait_for_timeout(350)
                st = J(s, "(() => { const S = window.__uni3d.surface();"
                          " return { px: +S.px.toFixed(1), pz: +S.pz.toFixed(1) }; })()")
                if abs(st["px"] - px) < 0.8 and abs(st["pz"] - pz) < 0.8:
                    break
                place()
            s.page.wait_for_timeout(700)
            s.shot(name)
        print("D 机位:", json.dumps(cam, ensure_ascii=False), flush=True)

    # ---------- F：玩家车（物理车）整备落地后的车身高度 ----------
    s.js("() => String(window.__wbVeh.start())")
    s.js("() => JSON.stringify(window.__wbVeh.groundPose(0, 96, 0))")
    run(s, 1.2)
    rig = J(s, "(() => { const V = window.__wbVeh, r = V.rig();"
               " return r ? { y: +r.y.toFixed(3), deck: V.deckAt(0, 96),"
               " cy: +(r.y - V.deckAt(0, 96)).toFixed(3) } : null; })()")
    print("F 玩家车:", json.dumps(rig, ensure_ascii=False), flush=True)
    carOk = bool(rig) and 0.1 < rig["cy"] < 1.4
    if carOk:
        s.js("() => { window.__uni3d.drive(true); return 'ok'; }")
        s.page.wait_for_timeout(900)
        s.shot("deck3")

    out = {"ok": (not badCar) and (not badPark) and hitNS and hitEW and bool(cam)
                and (not sink) and (not float_) and carOk,
           "cars": len(d["cars"]), "parked": d["parkedN"],
           "badCar": len(badCar), "badPark": len(badPark),
           "hitNS": hitNS, "hitEW": hitEW, "shot": bool(cam),
           "sink": len(sink), "float": len(float_), "tyreSets": len(tyres),
           "rigCy": rig["cy"] if rig else None,
           "deckNS": d["deckNS"], "deckEW": d["deckEW"], "cityY": d["cityY"]}
    print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

print("OUT", json.dumps(out, ensure_ascii=False))
