# -*- coding: utf-8 -*-
"""R171 体检：一次跑完，只为出「修改方案」提供事实。

采集项
  A 运行指标：三角/调用/可见楼/材质类型分布/灯光强度
  B trees() 的真实字段名（R170 遗留：r160_car.py 的树距过滤空转）
  C 四张现场图：街景白天 / 楼影下的车（车头端向）/ 夜景 / 人物
  D 控制台错误
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402
from PIL import Image                          # noqa: E402

OUT = Path(r"D:\wbshots")
ERRS = []


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def lum(p, box=(0.0, 0.30, 1.0, 0.92)):
    im = Image.open(p).convert("L")
    w, h = im.size
    im = im.crop((int(w * box[0]), int(h * box[1]), int(w * box[2]), int(h * box[3])))
    px = list(im.getdata())
    return round(sum(px) / len(px), 1)


with wb_session(width=1280, height=800, tag="r171") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_function("() => !!document.getElementById('skAlt')", timeout=60000)
    base = J(s, "window.__wbSpirit.read()")
    # 复位太阳：只回高度会让太阳从侧面打进整条街阴影
    s.js("window.__wbSpirit.apply('sunAlt', %s)" % base["base"]["alt"])
    s.js("window.__wbSpirit.apply('sunAz', %s)" % base["base"]["az"])
    s.page.wait_for_timeout(1600)

    # ---------- A 指标 ----------
    stat = J(s, """(() => {
      const S = window.__uni3d.surfScene();
      const types = {}; let tris = 0, calls = 0, inst = 0, meshes = 0;
      let sun = null, hemi = null, amb = null;
      S.traverse(o => {
        if (o.isDirectionalLight && !sun) sun = {i: +o.intensity.toFixed(2), c: o.color.getHexString()};
        if (o.isHemisphereLight && !hemi) hemi = {i: +o.intensity.toFixed(2)};
        if (o.isAmbientLight && !amb) amb = {i: +o.intensity.toFixed(2)};
        if (!(o.isMesh || o.isInstancedMesh)) return;
        meshes++;
        if (o.isInstancedMesh) inst++;
        const ms = Array.isArray(o.material) ? o.material : [o.material];
        for (const m of ms) if (m) types[m.type] = (types[m.type] || 0) + 1;
        const g = o.geometry;
        if (g) {
          const n = g.index ? g.index.count : (g.attributes.position ? g.attributes.position.count : 0);
          tris += Math.round(n / 3) * (o.isInstancedMesh ? o.count : 1);
        }
      });
      const info = window.__wbRenderer.info;
      return {meshes: meshes, instanced: inst, tris: tris,
              render: {calls: info.render.calls, tris: info.render.triangles},
              matTypes: types, sun: sun, hemi: hemi, amb: amb,
              env: !!S.environment,
              buildingTotal: (window.__uni3d.surfaceBuildings() || []).length};
    })()""")
    print("A 指标", json.dumps(stat, ensure_ascii=False), flush=True)

    # ---------- B trees() 字段 ----------
    tk = J(s, """(() => {
      const t = (window.__uni3d.trees ? window.__uni3d.trees() : []);
      return {n: t.length, first: t[0] || null, keys: t[0] ? Object.keys(t[0]) : []};
    })()""")
    print("B trees", json.dumps(tk, ensure_ascii=False)[:600], flush=True)

    # ---------- C 现场图 ----------
    shots = []

    def cam(px, pz, pitch, yaw, ms=1000):
        s.js("(() => { const U = window.__uni3d; if (U.driving()) U.drive(false);"
             " U.pos(%f, %f); U.view(%f, %f); return 'ok'; })()" % (px, pz, pitch, yaw))
        s.page.wait_for_timeout(ms)

    cam(0, 96, -0.06, 0, 1200)
    s.shot("street")
    shots.append("street")

    d = J(s, "window.__wbVeh.decks()")
    parked = [p for p in d["parked"] if 30 < math.hypot(p["x"], p["z"]) < 300]
    parked.sort(key=lambda p: math.hypot(p["x"], p["z"]))
    if parked:
        p = parked[0]
        px, pz = p["x"] + 0.9, p["z"] - 12.5
        yaw = math.atan2(-(p["x"] - px), -(p["z"] - pz))
        cam(px, pz, -0.30, yaw, 1200)
        s.shot("car-end")
        shots.append("car-end")

    # 人物：站到角色前 3.2 m
    hh = J(s, """(() => { const H = window.__wbHuman; const b = H.pos();
      return {x: +b.x.toFixed(2), z: +b.z.toFixed(2), y: +b.y.toFixed(2)}; })()""")
    print("C 人物位置", json.dumps(hh), flush=True)
    cam(hh["x"], hh["z"] - 3.2, -0.02, 0, 1200)
    s.shot("human")
    shots.append("human")

    day_l = lum(OUT / "r171-street.png")

    # ---------- 夜景 ----------
    s.js("window.__wbSpirit.apply('sunAlt', 4)")
    s.page.wait_for_timeout(2200)
    cam(0, 96, -0.06, 0, 1400)
    s.shot("night")
    shots.append("night")
    night_l = lum(OUT / "r171-night.png")

    errs = [e for e in ERRS if "favicon" not in e.lower() and "404" not in e]
    print("D 亮度 白天 %.1f / 夜间 %.1f" % (day_l, night_l), flush=True)
    print("E 错误", json.dumps(errs[:6], ensure_ascii=False), flush=True)
    print("RESULT", json.dumps({"shots": shots, "errs": len(errs)}, ensure_ascii=False), flush=True)
