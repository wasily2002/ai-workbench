# -*- coding: utf-8 -*-
r"""R209 视觉取证：星球从「一圈渐变」升级为程序化地表贴图（海陆 + 云层 + 自转 + 环影）。

仍然直接读画布像素判定，不看截图下结论：
  - 受光半球内一条横线的亮度标准差够大 → 真有海陆结构（纯渐变时约等于 2）
  - 相隔 2.5 s 两帧同一位置像素有变化 → 星球真的在自转
  - 开环后 r..2.5r 环带内的亮像素数显著增加 → 环带真的画出来了
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r209ws"
BASE = "http://127.0.0.1:8019"
USER, PWD = "r209demo", "r209-demo-pass"
OUT, ok_all = [], True

os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


LINE = r"""
() => {
  const c = document.getElementById('space'), g = c.getContext('2d');
  const s = window.__uni.ownScreen();
  const d = c.width / (window.innerWidth || c.width);
  const cx = s.x * d, cy = s.y * d, r = s.r * d;
  const out = [];
  for (let i = 0; i < 60; i++) {
    const u = -0.7 + (i / 59) * 0.9;          // 受光侧一段横线（避开夜面）
    const x = Math.round(cx + (-0.60) * r * 0.25 + u * r * 0.5);
    const y = Math.round(cy + u * 0.0);
    const p = g.getImageData(x, y, 1, 1).data;
    out.push(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
  }
  // 粗网格采样（开环前后逐点比对，避免把背景星光算成环）
  const grid = [];
  for (let yy = -3; yy <= 3; yy++) {
    for (let xx = -3.2; xx <= 3.2; xx += 0.1) {
      const x = Math.round(cx + xx * r), y = Math.round(cy + yy * r * 0.55);
      if (x < 0 || y < 0 || x >= c.width || y >= c.height) { grid.push(0); continue; }
      const p = g.getImageData(x, y, 1, 1).data;
      grid.push(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
    }
  }
  return {line: out, grid, r};
}
"""


def stdev(xs):
    m = sum(xs) / len(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r209") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2500)

        # 推到自己的星球特写（关掉跟随，否则机位每帧被飞船拉回）
        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(500)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1500)
        m1 = pg.evaluate(LINE)
        sd = stdev(m1["line"])
        say(sd > 6.0, "受光半球内有海陆结构（横线亮度标准差 > 6，纯渐变时约 2）",
            f"stdev={sd:.2f} r={m1['r']:.0f}")
        say(len(m1["grid"]) > 300, "已取基线网格用于开环前后比对", f"points={len(m1['grid'])}")
        s.shot("r209-a-planet-textured")

        # 自转：2.5 s 后同一批像素要有变化
        pg.wait_for_timeout(2500)
        m2 = pg.evaluate(LINE)
        diff = sum(abs(a - b) for a, b in zip(m1["line"], m2["line"])) / len(m1["line"])
        say(diff > 0.25, "星球在自转（2.5 s 后同一批像素平均变化 > 0.25）", f"diff={diff:.2f}")

        # 开环：环带区域亮像素数显著增加
        pg.evaluate("""() => {
          const r = document.getElementById('edRings'); if (r) { r.checked = true; r.dispatchEvent(new Event('change')); }
          const a = document.getElementById('edAtmo'); if (a) { a.value = 80; a.dispatchEvent(new Event('input')); }
        }""")
        pg.wait_for_timeout(1400)
        m3 = pg.evaluate(LINE)
        d2 = sum(1 for a, b in zip(m1["grid"], m3["grid"]) if abs(a - b) > 8)
        say(d2 > 40, "开环后环面区域有大片像素被点亮（同一网格逐点比对）", f"changed={d2} 点")
        s.shot("r209-b-rings-shadow")

        # 全景：确认没有把真实星空改坏
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = true; c.zoom = 0.55; }""")
        pg.wait_for_timeout(1800)
        s.shot("r209-c-real-sky-kept")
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

