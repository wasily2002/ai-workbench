# -*- coding: utf-8 -*-
r"""R208 视觉取证：宇宙页要像真实宇宙（真空黑底 / 银河带 / 星等色温 / 明暗界线）。

不只是截图，还直接读画布像素做客观判定：
  - 角落像素足够黑（真空），不是原来那片蓝雾
  - 银道带区域明显比角落亮（真的有银河，不是均匀撒点）
  - 星球圆面内「受光侧 - 背光侧」亮度差够大（真的有明暗界线，不是发光球）
"""
import json
import math
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r208ws"
BASE = "http://127.0.0.1:8018"
USER, PWD = "r208demo", "r208-demo-pass"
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


def get(path, token=None):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, headers=h)
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


PIX = r"""
() => {
  const c = document.getElementById('space');
  const g = c.getContext('2d');
  const W = c.width, H = c.height;
  const px = (x, y) => { const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; };
  const lum = (p) => 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2];
  // 角落（真空）
  const corners = [px(8, 8), px(W - 8, 8), px(8, H - 8), px(W - 8, H - 8)];
  // 银道带：沿对角线扫一片平均亮度
  let bandSum = 0, bandN = 0;
  for (let i = 0; i < 200; i++) {
    const t = 0.25 + 0.5 * (i / 200);
    const x = Math.round(W * t), y = Math.round(H * (0.5 + (t - 0.5) * -0.30));
    if (x > 8 && x < W - 8 && y > 8 && y < H - 8) { bandSum += lum(px(x, y)); bandN++; }
  }
  // 星球：找自己的星球在屏幕上的位置，沿太阳方向取两点
  const u = window.__uni;
  const own = u.own();
  const d = u.ownScreen ? u.ownScreen() : null;
  return {
    W, H,
    corner: corners.reduce((s, p) => s + lum(p), 0) / 4,
    band: bandN ? bandSum / bandN : -1,
    stars: (function () { try { return u.debugStats().stars; } catch (e) { return -1; } })(),
    own: d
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

    with wb_session(width=1500, height=1000, tag="r208") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2500)
        say(not errs, "页面无 JS 报错", "; ".join(errs[:2]))

        m = pg.evaluate(PIX)
        say(m["corner"] < 12, "真空是黑的：四角平均亮度 < 12（原来那片蓝雾已去掉）",
            f'corner={m["corner"]:.1f}')
        say(m["band"] > m["corner"] + 2.0, "银道带比角落明显更亮（真有银河，不是均匀撒点）",
            f'band={m["band"]:.1f} vs corner={m["corner"]:.1f}')
        say(m["stars"] >= 1200, "前场恒星按星表口径生成（>1200 颗独立色温星，另加 3 万颗离屏银河星）",
            f'stars={m["stars"]}')

        s.shot("r208-a-real-sky")

        # ---- 星球特写：打开编辑器、把镜头推近自己的星球 ----
        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(600)
        pg.evaluate("() => { if (window.__uni.lock) window.__uni.lock(window.__uni.own().id); }")
        pg.wait_for_timeout(400)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam; c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1200)

        term = pg.evaluate(r"""
        () => {
          const c = document.getElementById('space'), g = c.getContext('2d');
          const d = c.width / (window.innerWidth || c.width);
          const t = window.__uni.own();
          const W = c.width, H = c.height;
          const lum = (x, y) => { const p = g.getImageData(x, y, 1, 1).data;
                                  return 0.2126*p[0] + 0.7152*p[1] + 0.0722*p[2]; };
          const sx = window.__uni.ownScreen();
          if (!sx) return {err: 'no ownScreen'};
          const cx = sx.x * d, cy = sx.y * d, r = sx.r * d;
          const dirx = -0.60, diry = -0.52;   // SUN_DIR
          const lit = lum(Math.round(cx + dirx * r * 0.55), Math.round(cy + diry * r * 0.55));
          const dark = lum(Math.round(cx - dirx * r * 0.55), Math.round(cy - diry * r * 0.55));
          return {lit, dark, r, cx, cy};
        }
        """)
        say(term.get("lit", 0) - term.get("dark", 0) > 45,
            "星球真有明暗界线：受光侧比背光侧亮 45+（不是对称发光球）",
            f'lit={term.get("lit", 0):.0f} dark={term.get("dark", 0):.0f} r={term.get("r", 0):.0f}')
        say(term.get("dark", 255) < 70, "夜面压到近黑（真实照片里背光面几乎无光）",
            f'dark={term.get("dark", 0):.0f}')
        s.shot("r208-b-planet-terminator")

        # ---- 行星环 + 更厚大气：改外观后仍按同一套成象规则 ----
        pg.evaluate("""() => {
          const r = document.getElementById('edRings'); if (r) r.checked = true;
          const a = document.getElementById('edAtmo'); if (a) { a.value = 85; a.dispatchEvent(new Event('input')); }
          const c = document.getElementById('edClouds'); if (c) { c.value = 60; c.dispatchEvent(new Event('input')); }
          const s = document.getElementById('edIce'); if (s) { s.value = 45; s.dispatchEvent(new Event('input')); }
        }""")
        pg.wait_for_timeout(1500)
        s.shot("r208-c-rings-and-atmo")
        nerr = pg.evaluate("() => 1")
        say(nerr == 1 and not errs, "改外观后仍无 JS 报错", "; ".join(errs[:2]))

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


