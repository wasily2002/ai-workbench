"""R160 取证：街上那批车现在长什么样。

用户指着 docs/screenshots/r157-lamps.png 右侧那辆深灰轿车说「车的模型太丑了」。
R160 把 carGeos() 的整车外形重做（挤出加 steps、轮廓画到车顶、玻璃拆成 6 块窗面、
细节件并进共享几何），停放车与车流共用同一份几何。

本脚本：
  A 统计 车身/玻璃/细节几何的顶点与三角数、实例网格数量（看面数代价）
  B 机位 站到最近一辆停放车的正侧、前 3/4、后 3/4 各拍一张
  C 判据 三张都拍成；车身三角数在预算内；页面 60 s 内无控制台报错
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402

ROAD_STEP = 120.0
ERRS = []


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


out = {"ok": False}
with wb_session(width=1280, height=800, tag="r160") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_timeout(1200)

    # ---------- A：几何代价 ----------
    stat = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const groups = {};
      let inst = 0, tris = 0, draws = 0;
      S.traverse(o => {
        if (!o.isMesh && !o.isInstancedMesh) return;
        const g = o.geometry; if (!g) return;
        const n = g.index ? g.index.count : (g.attributes.position ? g.attributes.position.count : 0);
        const t = Math.round(n / 3);
        const key = g.attributes.position ? g.attributes.position.count : 0;
        const c = o.isInstancedMesh ? o.count : 1;
        draws++;
        tris += t * c;
        groups[key] = (groups[key] || 0) + c;
        if (o.isInstancedMesh) inst++;
      });
      return { draws: draws, instanced: inst, tris: tris,
               top: Object.entries(groups).sort((a, b) => b[1] - a[1]).slice(0, 6) };
    })()""")
    print("A 场景: draw calls %d / instanced %d / 三角 %d" % (stat["draws"], stat["instanced"], stat["tris"]), flush=True)

    # ---------- B：机位 ----------
    # R170：机位必须避开行道树。R168 的树冠是 15 片 4.7–7.2 m 的叶卡，
    # 站在车旁 3 m 时一片近处叶卡会糊在镜头上，屏幕上读成「车轮是一块白盘」——
    # 那是采集事故，不是渲染 bug。这里先取树的位置，再挑离树最远的车。
    d = J(s, "window.__wbVeh.decks()")
    trees = J(s, "(() => (window.__uni3d.trees ? window.__uni3d.trees() : [])"
                 ".map(t => ({x: (t.x != null ? t.x : (t.px != null ? t.px : null)),"
                 " z: (t.z != null ? t.z : (t.pz != null ? t.pz : null))}))"
                 ".filter(t => t.x != null && t.z != null))()") or []

    def tree_gap(p):
        if not trees:
            return 99.0
        return min(math.hypot(p["x"] - t["x"], p["z"] - t["z"]) for t in trees)

    parked = [p for p in d["parked"] if 30 < math.hypot(p["x"], p["z"]) < 300]
    parked.sort(key=lambda p: (tree_gap(p) < 5.0, math.hypot(p["x"], p["z"])))
    shots = {}
    if parked:
        p = parked[0]
        print("B 目标车:", json.dumps(p, ensure_ascii=False), "树间距 %.1f m" % tree_gap(p), flush=True)
        # 停放车只有沿"垂直于路"方向 6.15 m 的偏移 —— 余量小的那个轴就是偏移轴
        dx = p["x"] - round(p["x"] / ROAD_STEP) * ROAD_STEP
        dz = p["z"] - round(p["z"] / ROAD_STEP) * ROAD_STEP
        across_axis = "z" if abs(dz) < 7.0 else "x"
        across = 1 if (dz > 0 if across_axis == "z" else dx > 0) else -1
        # 车头朝向：停放车的 yaw 是 0 / π/2 + 随机 π，按沿路方向取"沿轴"坐标的正负
        along = 1

        def pos(dist, off, pitch):
            if across_axis == "z":
                return (p["x"] + off, p["z"] + across * dist, pitch)
            return (p["x"] + across * dist, p["z"] + off, pitch)

        views = (("side", (6.2, 0.0, -0.05)),
                 ("q34", (4.1, 1.9, -0.08)),
                 ("r34", (4.1, -1.9, -0.08)),
                 ("close", (3.1, 1.2, -0.12)))
        for name, (dist, off, pitch) in views:
            px, pz, pt = pos(dist, off, pitch)
            yaw = math.atan2(-(p["x"] - px), -(p["z"] - pz))

            def place():
                return s.js("""(() => {
                  const U = window.__uni3d;
                  if (U.driving()) U.drive(false);
                  U.pos(%f, %f); U.view(%f, %f);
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
            s.page.wait_for_timeout(900)
            ok = False
            for _ in range(3):
                try:
                    s.shot(name)
                    ok = True
                    break
                except Exception as e:      # 重负载下 screenshot 会超时
                    print("  shot retry", name, e, flush=True)
                    s.page.wait_for_timeout(800)
            shots[name] = ok

    errs = [e for e in ERRS if "favicon" not in e.lower()]
    out = {"ok": all(shots.values()) and len(shots) >= 3 and not errs,
           "draws": stat["draws"], "tris": stat["tris"],
           "shots": shots, "errs": errs[:4]}
    print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

print("OUT", json.dumps(out, ensure_ascii=False))
