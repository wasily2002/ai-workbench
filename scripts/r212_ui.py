# -*- coding: utf-8 -*-
r"""R212 视觉取证：星球换成离屏 WebGL 真球体（真法线 + 光向固定在视空间）。

检测点：
  - WebGL 通路真的启用（不是退回 2D 兜底）
  - 球体边缘抗锯齿（球外 2 px 的像素不是硬边）
  - 受光/背光两侧亮度差（明暗界线仍成立）
  - 自转 2.5 s 后地表像素有变化，但「受光面积占比」几乎不变 → 光向不随地表转
  - 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8022"
USER, PWD = "r212demo", "r212-demo-pass"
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
  const lum = (x, y) => { const p = g.getImageData(Math.round(x), Math.round(y), 1, 1).data;
                          return 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]; };
  const sx = -0.60, sy = -0.52;
  const lit = lum(cx + sx * r * 0.55, cy + sy * r * 0.55);
  const night = lum(cx - sx * r * 0.7, cy - sy * r * 0.7);
  // 受光面积占比：整球采样，亮度 > 30 的比例
  let on = 0, tot = 0;
  const grid = [];
  for (let j = -9; j <= 9; j++) {
    for (let i = -9; i <= 9; i++) {
      const ux = i / 9, uy = j / 9;
      if (ux * ux + uy * uy > 0.92) continue;
      const v = lum(cx + ux * r * 0.96, cy + uy * r * 0.96);
      grid.push(v);
      tot++; if (v > 70) on++;
    }
  }
  // 边缘抗锯齿：沿 +x 方向从 0.94r 到 1.06r 的亮度剖面，应有中间灰（不是 0 或亮）
  const edge = [];
  for (let k = 0; k <= 12; k++) {
    const rr = r * (0.94 + k / 12 * 0.12);
    edge.push(lum(cx + Math.cos(1.1) * rr, cy + Math.sin(1.1) * rr));
  }
  return {lit, night, onRatio: on / tot, grid, edge, r};
}
"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r212") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        gl = pg.evaluate("() => window.__uni.glInfo()")
        say(gl["ok"], "星球走的是 WebGL 真球体（不是 2D 兜底）", f"renderer={gl.get('renderer')} err={gl.get('err')}")

        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(400)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1200)
        m1 = pg.evaluate(JS)
        say(m1["lit"] > m1["night"] + 40, "明暗界线仍在（受光侧远亮于夜面）",
            f"lit={m1['lit']:.1f} night={m1['night']:.1f}")
        mid = [v for v in m1["edge"] if 3 < v < max(m1["edge"]) - 3]
        say(len(mid) >= 1, "球体边缘有过渡灰（抗锯齿，不是硬边）",
            f"edge={[round(v, 1) for v in m1['edge']]}")
        s.shot("r212-a-gl-planet")

        pg.wait_for_timeout(2500)
        m2 = pg.evaluate(JS)
        diff = sum(abs(a - b) for a, b in zip(m1["grid"], m2["grid"])) / len(m1["grid"])
        say(diff > 1.0, "自转 2.5 s 后地表像素确有变化", f"diff={diff:.2f}")
        say(abs(m2["onRatio"] - m1["onRatio"]) < 0.03,
            "受光面积占比几乎不变 → 光向固定在空间，不随地表自转",
            f"{m1['onRatio']:.3f} → {m2['onRatio']:.3f}")

        pg.evaluate("""() => { const r2 = document.getElementById('edRings');
                               if (r2) { r2.checked = true; r2.dispatchEvent(new Event('change')); } }""")
        pg.wait_for_timeout(1200)
        s.shot("r212-b-gl-with-rings")

        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = true; c.zoom = 0.6; }""")
        pg.wait_for_timeout(1500)
        s.shot("r212-c-gl-sky")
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
