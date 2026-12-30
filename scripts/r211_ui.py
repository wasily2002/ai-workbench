# -*- coding: utf-8 -*-
r"""R211 视觉取证：星际尘埃云体积感、晨昏线暖色、大气散射光晕。

按画布像素判定：
  - 晨昏线（垂直于光向过球心的那条线）上的 R-B 明显高于受光侧/夜面 → 真的被红化了
  - 球外 1.35r 受光侧的亮度高于远处背景，且高于同半径背光侧 → 有一层渐隐的大气
  - 尘埃云离屏图的覆盖率与亮度标准差达标 → 是有明有暗的团块，不是几个渐变圆
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8021"
USER, PWD = "r211demo", "r211-demo-pass"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


JS = r"""
() => {
  const c = document.getElementById('space'), g = c.getContext('2d');
  const s = window.__uni.ownScreen();
  const d = c.width / (window.innerWidth || c.width);
  const cx = s.x * d, cy = s.y * d, r = s.r * d;
  const px = (x, y) => { const p = g.getImageData(Math.round(x), Math.round(y), 1, 1).data;
                         return [p[0], p[1], p[2], 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]]; };
  const sx = -0.60, sy = -0.52;            // 光向（页面里的 SUN_DIR）
  // 晨昏线：垂直于光向、过球心的那条线
  const tx = -sy, ty = sx;
  const band = [], lit = [], night = [];
  for (let k = -8; k <= 8; k++) {
    const f = k / 8 * 0.8;
    band.push(px(cx + tx * f * r, cy + ty * f * r));
    lit.push(px(cx + sx * 0.6 * r + tx * f * 0.35 * r, cy + sy * 0.6 * r + ty * f * 0.35 * r));
    night.push(px(cx - sx * 0.75 * r + tx * f * 0.3 * r, cy - sy * 0.75 * r + ty * f * 0.3 * r));
  }
  const mean = (arr, i) => arr.reduce((a, p) => a + p[i], 0) / arr.length;
  const haloLit = px(cx + sx * r * 1.35, cy + sy * r * 1.35)[3];
  const haloDark = px(cx - sx * r * 1.35, cy - sy * r * 1.35)[3];
  const bgFar = px(cx + r * 6, cy + r * 6)[3];
  return {
    warmBand: +(mean(band, 0) - mean(band, 2)).toFixed(2),
    warmLit: +(mean(lit, 0) - mean(lit, 2)).toFixed(2),
    warmNight: +(mean(night, 0) - mean(night, 2)).toFixed(2),
    haloLit: +haloLit.toFixed(1), haloDark: +haloDark.toFixed(1), bgFar: +bgFar.toFixed(1),
    r,
  };
}
"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r211") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        st = pg.evaluate("() => window.__uni.debugStats()")
        neb = pg.evaluate("() => window.__uni.nebStats()")
        say(st["nebCanvas"] and neb and neb["cover"] > 0.05 and neb["sd"] > 4,
            "星际尘埃云是有明有暗的团块（覆盖率与亮度标准差达标）",
            f"cover={neb['cover']} sd={neb['sd']} mean={neb['mean']}")
        s.shot("r211-a-nebula-volumetric")

        # 星球特写：大气调到 0.9，看清晨昏线暖色与光晕
        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(400)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(900)
        # 大气 0：基线（没有暖带、没有光晕）
        pg.evaluate("""() => { const a = document.getElementById('edAtmo');
                               if (a) { a.value = 0; a.dispatchEvent(new Event('input')); } }""")
        pg.wait_for_timeout(900)
        base = pg.evaluate(JS)
        # 大气 0.9：晨昏线暖色 + 光晕
        pg.evaluate("""() => { const a = document.getElementById('edAtmo');
                               if (a) { a.value = 90; a.dispatchEvent(new Event('input')); } }""")
        pg.wait_for_timeout(1100)
        m = pg.evaluate(JS)
        dwarm = m["warmBand"] - base["warmBand"]
        say(dwarm > 2.0, "开大气后晨昏线上的色温明显变暖（R-B 上升，大气把斜射光红化）",
            f"band {base['warmBand']} → {m['warmBand']}（+{dwarm:.2f}）")
        say(m["haloLit"] > m["bgFar"] + 3 and m["haloLit"] > m["haloDark"],
            "球外受光侧有一层渐隐的大气光晕（且强于背光侧）",
            f"lit={m['haloLit']} dark={m['haloDark']} bg={m['bgFar']}（无大气时 lit={base['haloLit']}）")
        s.shot("r211-b-terminator-warm")

        # 缩小一点，看整颗星球外面的光晕
        pg.evaluate("""() => { const c = window.__uni.cam; c.zoom = 1.7; }""")
        pg.wait_for_timeout(1000)
        s.shot("r211-c-atmo-halo")
        say(not errs, "全程无 JS 报错", "; ".join(errs[:2]))

    print("\n".join(OUT))
    print("RESULT %s" % ("PASS" if ok_all else "FAIL"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\n".join(OUT))
        print("RESULT FAIL (exception)")
