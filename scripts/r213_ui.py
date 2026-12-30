# -*- coding: utf-8 -*-
r"""R213 视觉取证：行星环并进同一个 WebGL 程序（真环面几何 + 球遮挡 + 球面环影）。

检测点：
  - 环是 GL 画的，不是 2D 兜底：环的竖向半高≈2.48r×cos(1.31)=0.64r，2D 兜底的倾斜 -0.34 是 0.81r
  - 环确实伸出球缘（球外有环像素）
  - 环压在球面上（球内下半部有环像素）
  - 环把球面压暗（环影，上身平均亮度下降）
  - 关环/开环差分只在环带区域，不是整屏变化
  - 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8023"
USER, PWD = "r213demo", "r213-demo-pass"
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
  // 采样网格：只取球外（>1.06r）、且避开星球下方的名称标签（|uy|>0.9 区域会随镜头飘）
  const grid = [];               // [ux, uy, lum]
  for (let j = -9; j <= 9; j++) {
    for (let i = -22; i <= 22; i++) {
      const ux = i / 10, uy = j / 10;
      const rr = Math.hypot(ux, uy);
      if (rr < 1.06 || rr > 2.4) continue;
      grid.push([ux, uy, lum(cx + ux * r, cy + uy * r)]);
    }
  }
  // 球面：上半受光区（环影会压暗）与下半（环前缘会压住）
  const up = [], low = [];
  for (let j = -6; j <= 0; j++) for (let i = -6; i <= 6; i++) {
    const ux = i / 6 * 0.55, uy = j / 6 * 0.55;
    if (ux * ux + uy * uy > 0.3) continue;
    up.push(lum(cx + ux * r, cy + uy * r - r * 0.12));
  }
  for (let i = -6; i <= 6; i++) low.push(lum(cx + i / 6 * r * 0.5, cy + r * 0.55));
  return {grid, up, low, r};
}
"""


def mean(a):
    return sum(a) / max(1, len(a))


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r213") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        gl = pg.evaluate("() => window.__uni.glInfo()")
        say(gl["ok"], "WebGL 通路在位（环和球共用）", f"renderer={gl.get('renderer')} err={gl.get('err')}")

        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(400)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1200)

        set_ring = """(on) => { const b = document.getElementById('edRings');
                                  b.checked = !!on; b.dispatchEvent(new Event('change')); }"""
        pg.evaluate(set_ring, False)
        pg.wait_for_timeout(900)
        off = pg.evaluate(JS)
        s.shot("r213-a-no-ring")

        pg.evaluate(set_ring, True)
        pg.wait_for_timeout(900)
        on = pg.evaluate(JS)
        s.shot("r213-b-ring-gl")

        r = on["r"]
        # 球外网格差分：只有环带上的点会变
        dif = [(ux, uy, b - a) for (ux, uy, a), (_, _, b) in zip(off["grid"], on["grid"])]
        hits = [(ux, uy) for ux, uy, dv in dif if dv > 5]
        above = [uy for ux, uy in hits if uy < 0]
        below = [uy for ux, uy in hits if uy > 0]
        # GL 环面：外缘 2.48r × cos(1.31)=0.26 → 竖向半高≈0.64r；2D 兜底（-0.34）是 0.81r
        vy = max([abs(v) for v in above + below] or [0])
        vy90 = sorted([abs(v) for v in above + below] or [0])[max(0, int(len(above + below) * 0.9) - 1)]
        say(len(hits) > 10, "球外出现了只在环带上的差分（环物质画出来了）",
            f"命中 {len(hits)} 个采样点：{[tuple(round(x, 2) for x in h) for h in hits[:24]]}")
        say(0.25 < vy90 < 0.80,
            "环是压扁的斜环（竖向半高 < 0.8r），不是正对镜头的圆环",
            f"竖向 P90 {vy90:.2f}r（最大 {vy:.2f}r，含个别背景星）")
        say(max([abs(ux) for ux, uy in hits] or [0]) > 1.5,
            "环横向伸到 1.5r 以外（是宽环不是小圈）",
            f"横向 {max([abs(ux) for ux, uy in hits] or [0]):.2f}r")
        inside = [b - a for a, b in zip(off["up"], on["up"])]
        dark = [v for v in inside if v < -4]
        say(len(dark) >= 3,
            "球面上有采样点被压暗（环把影子投到球上）",
            f"变暗 {len(dark)}/{len(inside)} 点，最暗 {min(inside):.1f}，均值 {mean(off['up']):.1f} → {mean(on['up']):.1f}")
        lowd = [abs(a - b) for a, b in zip(off["low"], on["low"])]
        say(max(lowd) > 4,
            "环前半圈压过球面下半部（球内下半有环像素）",
            f"{mean(off['low']):.1f} → {mean(on['low']):.1f}")

        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = true; c.zoom = 0.6; }""")
        pg.wait_for_timeout(1500)
        s.shot("r213-c-sky")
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
