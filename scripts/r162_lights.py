"""R162 取证：车灯与昼夜随太阳高度联动。

R157 只做了车流的刹车/转向灯语；停放车与玩家车的大灯是恒定浅色玻璃，
精灵把太阳压到 5° 之后整条街一辆车都不亮、天也还是蓝的。R162 用 sunAlt 算
0..1 的夜因子，统一驱动 车灯 emissive / 尾灯色 / 平行光强度色温 / 半球光 /
雾色 / 天穹天顶与地平线 / 天空里的太阳方向。

本脚本：
  A 白天基线：材质 + 光照快照
  B 同一辆车四个机位拍 day（正侧、前 3/4、车头端向、车尾端向）
  C 精灵真指令「天黑」→ 点计划卡「就这么做」，轮询到材质真的换了夜间值
  D 同四个机位拍 night，并用 PIL 统计白天/夜间的平均亮度差
  E 判据 八张都拍成；夜间大灯 emissiveIntensity ≥ 1.5；画面整体亮度显著下降；无控制台错误
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402
from PIL import Image                          # noqa: E402

ROAD_STEP = 120.0
OUT = Path(r"D:\wbshots")
ERRS = []

PROBE = """(() => {
  const S = window.__uni3d.surfScene();
  let head = null, lamp = null, sun = null, hemi = null;
  S.traverse(o => {
    if (o.isDirectionalLight && !sun) sun = { i: +o.intensity.toFixed(2), c: '#' + o.color.getHexString() };
    if (o.isHemisphereLight && !hemi) hemi = { i: +o.intensity.toFixed(2) };
    const m = o.material; if (!m || !m.emissive) return;
    if (m.emissive.getHexString() === 'ffedc9' && m.type !== 'MeshBasicMaterial')
      head = { c: '#' + m.color.getHexString(), i: +(m.emissiveIntensity || 0).toFixed(2), n: o.count || 1 };
  });
  return { sun: sun, hemi: hemi, head: head };
})()"""


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def mean_lum(p):
    im = Image.open(p).convert("L")
    # 只看画面下半（车与路面），上半是天空，天空受天穹插值影响更大但我们想验"世界变暗"
    w, h = im.size
    im = im.crop((0, int(h * 0.30), w, int(h * 0.92)))
    px = list(im.getdata())
    return round(sum(px) / len(px), 1)


out = {"ok": False}
with wb_session(width=1280, height=800, tag="r162") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    # 精灵的太阳高度持久化在 localStorage：上一轮取证把它压到 5° 了，新页一进来就是夜。
    # 白天基线必须先等精灵面板挂好、再显式回正午（太早调用时滑块还没绑，spSet 会抛错）。
    s.page.wait_for_function("() => !!document.getElementById('skAlt')", timeout=60000)
    base = J(s, "window.__wbSpirit.read()")
    print("A0 基准/现状:", json.dumps(base, ensure_ascii=False), flush=True)
    # 太阳高度与方位都是持久化的：只回正午高度、留着上一轮的方位，太阳会从侧面 118° 打进来，
    # 两侧 60 m 的楼把整条街罩在阴影里 —— 拍出来的"白天"比夜里还暗。两个都复位。
    s.js("window.__wbSpirit.apply('sunAlt', %s)" % (base["base"]["alt"]))
    s.js("window.__wbSpirit.apply('sunAz', %s)" % (base["base"]["az"]))
    for _ in range(20):
        s.page.wait_for_timeout(250)
        sun_i = J(s, """(() => { let i = 0;
          window.__uni3d.surfScene().traverse(o => { if (o.isDirectionalLight && !i) i = o.intensity; });
          return i; })()""")
        if sun_i and sun_i > 1.4:
            break
    s.page.wait_for_timeout(1000)
    print("A0 白天太阳强度:", sun_i, flush=True)

    day = J(s, PROBE)
    print("A 白天:", json.dumps(day, ensure_ascii=False), flush=True)

    d = J(s, "window.__wbVeh.decks()")
    parked = [p for p in d["parked"] if 30 < math.hypot(p["x"], p["z"]) < 300]
    parked.sort(key=lambda p: math.hypot(p["x"], p["z"]))
    if not parked:
        raise SystemExit("没有可用停放车")
    p = parked[0]
    print("B 目标车:", json.dumps(p, ensure_ascii=False), flush=True)
    dx = p["x"] - round(p["x"] / ROAD_STEP) * ROAD_STEP
    dz = p["z"] - round(p["z"] / ROAD_STEP) * ROAD_STEP
    across_axis = "z" if abs(dz) < 7.0 else "x"
    across = 1 if (dz > 0 if across_axis == "z" else dx > 0) else -1

    # 垂直路方向 dist + 沿路方向 off：
    #   side  = 站在车身正侧 6.2 m（看车门/肩线/轮辋）
    #   q34   = 前 3/4
    #   endA / endB = 沿路 ±6.0 m，正对车头/车尾（只有这两个机位能看见大灯与尾灯）
    VIEWS = {"side": (6.2, 0.0, -0.05),
             "q34": (4.1, 1.9, -0.08),
             "endA": (0.9, 12.5, -0.30),
             "endB": (0.9, -12.5, -0.30)}

    def place(name):
        dist, off, pitch = VIEWS[name]
        if across_axis == "z":
            px, pz = p["x"] + off, p["z"] + across * dist
        else:
            px, pz = p["x"] + across * dist, p["z"] + off
        yaw = math.atan2(-(p["x"] - px), -(p["z"] - pz))

        def go():
            return s.js("""(() => {
              const U = window.__uni3d;
              if (U.driving()) U.drive(false);
              U.pos(%f, %f); U.view(%f, %f);
              return 'ok';
            })()""" % (px, pz, pitch, yaw))

        go()
        for _ in range(6):
            s.page.wait_for_timeout(320)
            st = J(s, "(() => { const S = window.__uni3d.surface();"
                      " return { px: +S.px.toFixed(1), pz: +S.pz.toFixed(1) }; })()")
            if abs(st["px"] - px) < 0.8 and abs(st["pz"] - pz) < 0.8:
                break
            go()
        s.page.wait_for_timeout(700)

    def shoot(name):
        for _ in range(3):
            try:
                s.shot(name)
                return OUT / ("r162-%s.png" % name)
            except Exception as e:
                print("  shot retry", name, e, flush=True)
                s.page.wait_for_timeout(700)
        return None

    # 玩家车（蓝车）：车头正前方 7.5 m、俯角 -0.22。停放车只有车灯自发光 + 地面光斑，
    # 玩家车额外有两枚朝相机的 Sprite 光晕，只有这个机位能看到。
    CAR_JS = """(() => { let g = null;
      window.__uni3d.surfScene().traverse(o => { if (o.userData && o.userData.whl) g = o; });
      return g ? { x: +g.position.x.toFixed(2), z: +g.position.z.toFixed(2), yaw: +(g.rotation.y).toFixed(3) } : null; })()"""

    def place_car():
        c = J(s, CAR_JS)
        if not c:
            return False
        px = c["x"] - math.sin(c["yaw"]) * 7.5
        pz = c["z"] - math.cos(c["yaw"]) * 7.5
        yaw = math.atan2(-(c["x"] - px), -(c["z"] - pz))
        s.js("""(() => { const U = window.__uni3d;
          if (U.driving()) U.drive(false); U.pos(%f, %f); U.view(-0.22, %f); return 'ok'; })()""" % (px, pz, yaw))
        s.page.wait_for_timeout(900)
        return True

    files = {}
    for v in VIEWS:
        place(v)
        f = shoot(v + "-day")
        if f:
            files[v + "-day"] = f
    if place_car():
        f = shoot("carfront-day")
        if f:
            files["carfront-day"] = f

    # ---------- C：精灵真指令入夜 ----------
    print("C 解析:", json.dumps(J(s, "window.__wbSpirit.parse('天黑')"), ensure_ascii=False), flush=True)
    s.js("window.__wbSpirit.handle('天黑')")
    clicked = "no-card"
    for _ in range(12):
        s.page.wait_for_timeout(350)
        clicked = s.js("""(() => {
          const b = [...document.querySelectorAll('#spiritFeed .pbtn.primary')].pop();
          if (!b) return 'no-card';
          b.click(); return 'clicked';
        })()""")
        if clicked == "clicked":
            break
    print("C 计划卡:", clicked, flush=True)
    night = None
    for _ in range(30):
        s.page.wait_for_timeout(300)
        night = J(s, PROBE)
        if night["head"] and night["head"]["i"] >= 1.5:
            break
    print("C 夜间:", json.dumps(night, ensure_ascii=False), flush=True)
    s.page.wait_for_timeout(900)

    for v in VIEWS:
        place(v)
        f = shoot(v + "-night")
        if f:
            files[v + "-night"] = f
    if place_car():
        f = shoot("carfront-night")
        if f:
            files["carfront-night"] = f

    # 车灯实例网格：日间要整批不可见（多一个 draw call 都不该有），夜间要在、要覆盖 460 台
    beamst = J(s, """(() => { let o = null;
      window.__uni3d.surfScene().traverse(x => { if (x.isInstancedMesh && x.material && x.material.map
        && x.material.blending === 2 && x.count > 100) o = { n: x.count, vis: x.visible,
        op: +x.material.opacity.toFixed(2) }; });
      return o; })()""")
    print("E 光束实例:", json.dumps(beamst, ensure_ascii=False), flush=True)
    lum = {k: mean_lum(str(v)) for k, v in files.items()}
    print("D 亮度:", json.dumps(lum, ensure_ascii=False), flush=True)
    drop = (lum.get("side-day", 0) - lum.get("side-night", 0)) if "side-day" in lum and "side-night" in lum else 0
    errs = [e for e in ERRS if "favicon" not in e.lower() and "404" not in e]
    ok = (len(files) >= 10 and night and night["head"] and night["head"]["i"] >= 1.5
          and night["sun"]["i"] < day["sun"]["i"] * 0.6 and drop > 8
          and beamst and beamst["n"] > 100 and beamst["vis"] and beamst["op"] > 0.5 and not errs)
    out = {"ok": bool(ok), "shots": len(files), "day": day, "night": night, "beams": beamst,
           "lum": lum, "lum_drop": round(drop, 1), "errs": errs[:4]}
    print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)

print("OUT", json.dumps(out, ensure_ascii=False))
