"""R163 取证：整体写实化（GTA 方向），去卡通。

用户看了 r162-endA-day.png 说「做的和卡通游戏一样太差了，要和侠盗飞车一样」。
本轮不改模型、不加道具，只动"画面这一层"四件事：
  ① #scene 色彩分级（低饱和 + 高对比 + 微提亮）；
  ② 地球天顶/地平线配色去饱和（0x2f6fb5/0xcfe3f5 -> 0x4c7396/0xd2d9de）；
  ③ 天空 shader 加地平线雾霭层（h<0.30 叠中性灰）；
  ④ 大气透视 ×1.28 + 半球光 1.42->1.06 + 曝光 0.91/0.95 + 太阳基准 40°->34°。

本脚本与 r162 同机位重拍白天（side/q34/endA/endB/carfront），加两个"街头观感"机位
（street 人视平视、aerial 俯视 120 m），然后按同机位把 after 图与 r162 的 before 图
逐张比：平均饱和度必须降、亮度标准差（对比度）必须升、画面上 28% 的天空带
饱和度必须降。判据全绿才算通过。
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402
from PIL import Image                          # noqa: E402
import numpy as np                             # noqa: E402

ROAD_STEP = 120.0
OUT = Path(r"D:\wbshots")
ERRS = []


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def stats(p):
    a = np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)
    lum = a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    sat = np.where(mx > 1, (mx - mn) / np.maximum(mx, 1.0), 0.0)
    h = a.shape[0]
    sky = slice(0, int(h * 0.28))
    return {
        "lum": round(float(lum.mean()), 2),
        "std": round(float(lum.std()), 2),
        "sat": round(float(sat.mean()) * 100, 2),
        "sky_sat": round(float(sat[sky].mean()) * 100, 2),
        "sky_lum": round(float(lum[sky].mean()), 2),
    }


out = {"ok": False}
with wb_session(width=1280, height=800, tag="r163") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_function("() => !!document.getElementById('skAlt')", timeout=60000)
    base = J(s, "window.__wbSpirit.read()")
    print("A0 基准:", json.dumps(base, ensure_ascii=False), flush=True)
    s.js("window.__wbSpirit.apply('sunAlt', %s)" % base["base"]["alt"])
    s.js("window.__wbSpirit.apply('sunAz', %s)" % base["base"]["az"])
    for _ in range(20):
        s.page.wait_for_timeout(250)
        sun_i = J(s, """(() => { let i = 0;
          window.__uni3d.surfScene().traverse(o => { if (o.isDirectionalLight && !i) i = o.intensity; });
          return i; })()""")
        if sun_i and sun_i > 1.4:
            break
    s.page.wait_for_timeout(1000)

    css = J(s, """(() => { const c = document.getElementById('scene');
      const g = getComputedStyle(c);
      return { filter: g.filter, exp: +window.__wbRenderer.toneMappingExposure.toFixed(2) }; })()""")
    print("A1 分级/曝光:", json.dumps(css, ensure_ascii=False), flush=True)

    light = J(s, """(() => { let sun = null, hemi = null, fog = 0;
      const S = window.__uni3d.surfScene();
      S.traverse(o => {
        if (o.isDirectionalLight && !sun) sun = +o.intensity.toFixed(2);
        if (o.isHemisphereLight && !hemi) hemi = +o.intensity.toFixed(2);
      });
      if (S.fog) fog = +S.fog.density.toFixed(6);
      return { sun: sun, hemi: hemi, fog: fog }; })()""")
    print("A2 光照:", json.dumps(light, ensure_ascii=False), flush=True)

    d = J(s, "window.__wbVeh.decks()")
    parked = [p for p in d["parked"] if 30 < math.hypot(p["x"], p["z"]) < 300]
    parked.sort(key=lambda p: math.hypot(p["x"], p["z"]))
    if not parked:
        raise SystemExit("没有可用停放车")
    p = parked[0]
    dx = p["x"] - round(p["x"] / ROAD_STEP) * ROAD_STEP
    dz = p["z"] - round(p["z"] / ROAD_STEP) * ROAD_STEP
    across_axis = "z" if abs(dz) < 7.0 else "x"
    across = 1 if (dz > 0 if across_axis == "z" else dx > 0) else -1

    # 与 r162 完全一致的四个车机位：after/before 才能逐张比
    VIEWS = {"side": (6.2, 0.0, -0.05),
             "q34": (4.1, 1.9, -0.08),
             "endA": (0.9, 12.5, -0.30),
             "endB": (0.9, -12.5, -0.30)}

    def go(px, pz, pitch, yaw):
        s.js("""(() => {
          const U = window.__uni3d;
          if (U.driving()) U.drive(false);
          U.pos(%f, %f); U.view(%f, %f);
          return 'ok';
        })()""" % (px, pz, pitch, yaw))
        for _ in range(6):
            s.page.wait_for_timeout(320)
            st = J(s, "(() => { const S = window.__uni3d.surface();"
                      " return { px: +S.px.toFixed(1), pz: +S.pz.toFixed(1) }; })()")
            if abs(st["px"] - px) < 0.8 and abs(st["pz"] - pz) < 0.8:
                break
            s.js("""(() => { const U = window.__uni3d;
              if (U.driving()) U.drive(false); U.pos(%f, %f); U.view(%f, %f); return 'ok'; })()"""
                 % (px, pz, pitch, yaw))
        s.page.wait_for_timeout(700)

    def place(name):
        dist, off, pitch = VIEWS[name]
        if across_axis == "z":
            px, pz = p["x"] + off, p["z"] + across * dist
        else:
            px, pz = p["x"] + across * dist, p["z"] + off
        yaw = math.atan2(-(p["x"] - px), -(p["z"] - pz))
        go(px, pz, pitch, yaw)

    def shoot(name):
        for _ in range(3):
            try:
                s.shot(name)
                return OUT / ("r163-%s.png" % name)
            except Exception as e:
                print("  shot retry", name, e, flush=True)
                s.page.wait_for_timeout(700)
        return None

    files = {}
    for v in VIEWS:
        place(v)
        f = shoot(v)
        if f:
            files[v] = f

    # 街头观感机位：站到离车最近的那个路口正中心，沿街平视看纵深。
    # （上一版直接沿路 ±22 m 站，落点撞进了楼里 —— 停放车贴着人行道，退 22 m 就到街区内部了。）
    X0 = round(p["x"] / ROAD_STEP) * ROAD_STEP
    Z0 = round(p["z"] / ROAD_STEP) * ROAD_STEP
    s.js("""(() => { const U = window.__uni3d;
      if (U.driving()) U.drive(false); U.pos(%f, %f); U.view(0.0, %f); return 'ok'; })()"""
         % (X0, Z0, math.pi / 2 if across_axis == "z" else 0.0))
    s.page.wait_for_timeout(1000)
    f = shoot("street")
    if f:
        files["street"] = f

    # 第三人称追尾（GTA 的主视角）：上车后相机自动落到车后，画面里同时有车、街、楼。
    s.js("window.__uni3d.drive(true)")
    s.page.wait_for_timeout(2200)
    f = shoot("chase")
    if f:
        files["chase"] = f
    s.js("(() => { const U = window.__uni3d; if (U.driving()) U.drive(false); return 'ok'; })()")
    s.page.wait_for_timeout(600)

    after = {k: stats(str(v)) for k, v in files.items()}
    print("B after:", json.dumps(after, ensure_ascii=False), flush=True)

    before = {}
    for k in ("side", "q34", "endA", "endB"):
        b = OUT / ("r162-%s-day.png" % k)
        if b.exists():
            before[k] = stats(str(b))
    print("C before(r162):", json.dumps(before, ensure_ascii=False), flush=True)

    pairs = []
    for k, a in after.items():
        b = before.get(k)
        if not b:
            continue
        pairs.append({"view": k,
                      "sat": [b["sat"], a["sat"]],
                      "std": [b["std"], a["std"]],
                      "sky_sat": [b["sky_sat"], a["sky_sat"]],
                      "d_sat": round(a["sat"] - b["sat"], 2),
                      "d_std": round(a["std"] - b["std"], 2),
                      "d_sky": round(a["sky_sat"] - b["sky_sat"], 2)})
    print("D 对比:", json.dumps(pairs, ensure_ascii=False), flush=True)

    errs = [e for e in ERRS if "favicon" not in e.lower() and "404" not in e]
    sat_ok = all(x["d_sat"] < 0 for x in pairs) if pairs else False
    std_ok = all(x["d_std"] > 0 for x in pairs) if pairs else False
    sky_ok = all(x["d_sky"] < 0 for x in pairs) if pairs else False
    ok = (len(files) >= 6 and css["filter"] != "none" and abs(css["exp"] - 0.95) < 0.02
          and light["hemi"] < 1.1 and light["sun"] > 1.4
          and len(pairs) == 4 and sat_ok and std_ok and sky_ok and not errs)
    out = {"ok": bool(ok), "shots": len(files), "css": css, "light": light,
           "after": after, "pairs": pairs, "errs": errs[:4]}
    print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

print("OUT ok:", out["ok"])
