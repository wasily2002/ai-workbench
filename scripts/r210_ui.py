# -*- coding: utf-8 -*-
r"""R210 视觉取证：山体自阴影（relief）、环缝细化、亮星绕射环。

仍按画布像素判定：
  - 贴图相邻像素亮度差均值够大 → 山体真的有明暗起伏，而不是一层平色
  - 沿环面大轴取径向剖面，亮度峰谷交替次数够多 → 环被细分成了多条环缝
  - 有星芒的亮星数量 > 0 且能拍到绕射环
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8020"
USER, PWD = "r210demo", "r210-demo-pass"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    h = {"Content-Type": "application/json"}
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


PROFILE = r"""
() => {
  const c = document.getElementById('space'), g = c.getContext('2d');
  const s = window.__uni.ownScreen();
  const d = c.width / (window.innerWidth || c.width);
  const cx = s.x * d, cy = s.y * d, r = s.r * d;
  const tilt = -0.34, prof = [];
  for (let k = 0; k <= 80; k++) {
    const rr = r * (1.20 + k / 80 * 1.35);
    const x = Math.round(cx + Math.cos(tilt) * rr), y = Math.round(cy + Math.sin(tilt) * rr);
    if (x < 0 || y < 0 || x >= c.width || y >= c.height) { prof.push(0); continue; }
    const p = g.getImageData(x, y, 1, 1).data;
    prof.push(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
  }
  // 受光半球（左半边）铺一张 40×18 的采样网，用整体亮度标准差衡量「有海陆」
  const l = [];
  for (let j = 0; j < 18; j++) {
    for (let i = 0; i < 40; i++) {
      const xx = -0.30 + (i / 39) * 0.62;      // 相对球心的横向位置（偏受光侧）
      const yy = -0.55 + (j / 17) * 1.1;
      if (xx * xx + yy * yy > 0.90) continue;
      const x = Math.round(cx + xx * r), y = Math.round(cy + yy * r);
      const p = g.getImageData(x, y, 1, 1).data;
      l.push(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
    }
  }
  return {prof, line: l, r};
}
"""


def stdev(xs):
    m = sum(xs) / len(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5


def count_peaks(xs, lo=0.8):
    """数亮度剖面的峰谷交替次数（间隔 ≥2 个采样点，幅差 > lo）"""
    seq = []
    for v in xs:
        if seq and abs(v - seq[-1][1]) < lo:
            seq[-1][1] = v
        else:
            seq.append([len(seq), v])
    vals = [v for _, v in seq]
    turn = 0
    for i in range(1, len(vals) - 1):
        if (vals[i] - vals[i - 1]) * (vals[i + 1] - vals[i]) < 0 and abs(vals[i] - vals[i + 1]) > lo:
            turn += 1
    return turn


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r210") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2500)

        st = pg.evaluate("() => window.__uni.debugStats()")
        say(st["spike"] > 0, "有星芒的亮星存在（衍射环只画在它们身上）", f"spike={st['spike']} / stars={st['stars']}")

        tex = pg.evaluate("() => window.__uni.texStats()")
        say(tex["color"]["nbr"] > 2.5, "贴图相邻像素亮度差达标 → 山体有明暗起伏",
            f"nbr={tex['color']['nbr']} sd={tex['color']['sd']}")

        # 特写
        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(400)
        pg.evaluate("""() => { const t = window.__uni.own(); const c = window.__uni.cam;
                               c.follow = false; c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1200)
        pg.evaluate("""() => { const a = document.getElementById('edAtmo'); if (a) { a.value = 45; a.dispatchEvent(new Event('input')); } }""")
        pg.wait_for_timeout(900)
        m = pg.evaluate(PROFILE)
        sd = stdev(m["line"])
        say(sd > 6.0, "受光半球横线亮度标准差达标（有海陆）", f"stdev={sd:.2f} r={m['r']:.0f}")
        s.shot("r210-a-relief")

        # 开环 → 径向剖面数环缝
        pg.evaluate("""() => { const r2 = document.getElementById('edRings');
                               if (r2) { r2.checked = true; r2.dispatchEvent(new Event('change')); } }""")
        pg.wait_for_timeout(1200)
        m2 = pg.evaluate(PROFILE)
        turns = count_peaks(m2["prof"], 0.8)
        say(turns >= 8, "环面径向剖面峰谷交替次数达标 → 环被细分成多条环缝", f"turns={turns}")
        s.shot("r210-b-ringlets")

        # 全景：留着真实星空与绕射环
        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = true; c.zoom = 0.6; }""")
        pg.wait_for_timeout(1500)
        s.shot("r210-c-sky-diffraction")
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
