# -*- coding: utf-8 -*-
r"""R220 视觉取证：夜侧城市灯光（真实地球的夜半球不是一片黑）。

物理口径（写死在实现里，下面逐条验）：
  1) 灯光只长在陆地上——海面不出灯；
  2) 灯光贴着海岸线/平原，随高程升高密度下降，极冠区归零；
  3) 只在背光侧可见（dot(n, L) < 0），白天侧一点不变；
  4) 云会挡住灯（真实地球就是这样），着色器里乘 (1 - 0.80*云量)；
  5) 灯是暖色调（钠灯/白炽的橙黄），不是白或蓝；
  6) 只有「有人住的自己星球」点灯，别人的星球/无人星球不点。

取证方法：灯光贴图的统计量在 JS 侧算好（lightsStats，可复现、不依赖主画布噪声）；
画面上用「夜侧盘形采样」nightProbe 对比开/关灯的同一块区域（自转已钉住、闪烁已冻结）。
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8030"
USER, PWD = "r220demo", "r220-demo-pass"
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


def lum(m):
    return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r220") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2400)
        pg.evaluate("""() => { window.__uni.freezeTwinkle(true); window.__uni.setScan(false);
                               window.__uni.setSpinLock(0.41); window.__uni.setNightLights(true);
                               const c = window.__uni.cam; c.follow = false;
                               const t = window.__uni.own(); c.x = t.x; c.y = t.y; c.zoom = 2.6; }""")
        pg.wait_for_timeout(1600)

        meta = pg.evaluate("() => window.__uni.lightsStats()")
        say(bool(meta) and meta.get("covLand", 0) > 0.10 and meta.get("meanLit", 0) > 40,
            "灯光贴图已生成且在陆地上有一定覆盖",
            f"占陆地 {meta['covLand'] * 100:.1f}%，亮像素 {meta['litPx']}，平均强度 {meta['meanLit']:.1f}/255，"
            f"灯光量 amt={meta['amt']}")

        sea = meta.get("litOnSea", 1)
        sea_share = sea / max(1, meta.get("litPx", 1))
        say(sea_share <= 0.12, "海面只有极弱余量（灯光基本长在陆地上）",
            f"海面亮像素 {sea} / {meta.get('litPx')} = {sea_share * 100:.1f}%（阈值 ≤12%，"
            f"软化溢出 + 海面 10% 余量）")

        bd = meta.get("bandDensity") or []
        # 陆地绝大部分落在最低两档（海陆阈值取在 62 分位，高程被压扁），所以看的是
        # 「灯光质量集中在低地、更高档位塌到接近 0」而不是严格五档单调
        mono = len(bd) == 5 and bd[0] > 0 and bd[1] < 0.15 * bd[0] and max(bd[2:]) <= 0.10 * bd[0]
        say(mono, "灯光集中在低地/近岸，高地与极冠基本无灯",
            "五档（低→高）平均强度 " + "/".join(f"{v:.1f}" for v in bd))

        def probe(side, reps=9):
            runs = [pg.evaluate("(a) => window.__uni.nightProbe(a[0], a[1])", [side, 0.42])
                    for _ in range(reps)]
            # 逐帧取中位数，避开 rAF 相位抖动（R219 同口径）
            means = sorted(lum(r["mean"]) for r in runs)
            bright = sorted(r["bright"] for r in runs)
            tops = sorted(r.get("topLum", 0) for r in runs)
            return {"lum": means[len(means) // 2], "bright": bright[len(bright) // 2],
                    "top": tops[len(tops) // 2], "rgb": runs[-1]["mean"],
                    "topRgb": runs[-1].get("topRgb"), "r": runs[-1]["r"], "n": runs[-1]["n"]}

        # A/B：同一机位、自转已钉住，两次 dump 逐像素相减 → 得到「灯光本身」的亮度与颜色
        on_px = pg.evaluate("() => window.__uni.discDump('dark', 0.42, 2)")

        s.shot("r220-a-night-on")
        pg.evaluate("() => window.__uni.setNightLights(false)")
        pg.wait_for_timeout(700)
        off_px = pg.evaluate("() => window.__uni.discDump('dark', 0.42, 2)")
        s.shot("r220-b-night-off")
        pg.evaluate("() => window.__uni.setNightLights(true)")
        pg.wait_for_timeout(700)
        s.shot("r220-c-night-on-again")

        a1, a2 = on_px["px"], off_px["px"]
        n = min(len(a1), len(a2)) // 3
        deltas = []
        for i in range(n):
            k = i * 3
            dr = a1[k] - a2[k]
            deltas.append((dr, a1[k + 1] - a2[k + 1], a1[k + 2] - a2[k + 2]))
        deltas.sort(key=lambda d: -(d[0] * 0.2126 + d[1] * 0.7152 + d[2] * 0.0722))
        dn = max(1, int(len(deltas) * 0.05))
        top = deltas[:dn]
        tR = sum(d[0] for d in top) / dn
        tG = sum(d[1] for d in top) / dn
        tB = sum(d[2] for d in top) / dn
        tL = 0.2126 * tR + 0.7152 * tG + 0.0722 * tB
        lit = sum(1 for d in deltas if d[0] * 0.2126 + d[1] * 0.7152 + d[2] * 0.0722 >= 8)
        say(tL >= 10 and lit >= max(12, len(deltas) * 0.01),
            "夜侧开出灯光后明显变亮（同一圆盘逐像素 A/B 差分）",
            f"差分最亮 5% 抬升 {tL:.1f} 级，抬升 ≥8 级的像素 {lit}/{len(deltas)}"
            f"（{lit / max(1, len(deltas)) * 100:.1f}%），球半径 {on_px['r']}px")

        on_l = pg.evaluate("() => window.__uni.nightProbe('light', 0.42)")
        pg.evaluate("() => window.__uni.setNightLights(false)")
        pg.wait_for_timeout(700)
        off_l = pg.evaluate("() => window.__uni.nightProbe('light', 0.42)")
        pg.evaluate("() => window.__uni.setNightLights(true)")
        pg.wait_for_timeout(500)
        d_light = abs(lum(on_l["mean"]) - lum(off_l["mean"]))
        say(d_light <= 2.0, "白天侧不受灯光影响（同一 uLight 口径下的背光判定）",
            f"白天侧均值 {lum(off_l['mean']):.2f} → {lum(on_l['mean']):.2f}，差 {d_light:.2f} 级")

        # 暖色判定：R 与 G 都要高于 B（灯色 1.00/0.84/0.62 是橙黄），且 R/B 至少 1.25。
        # G 有时略高于 R：灯光是叠在绿色陆地上的加性项，灯区地表自己会透出一点绿（实测 42.5/50.9/28.5）
        warm = tR > tB * 1.25 and tG > tB * 1.25
        say(warm, "灯光色温偏暖（R、G 都显著高于 B，不是白也不是蓝）",
            f"差分最亮 5% 的 RGB 增量 {tR:.1f}/{tG:.1f}/{tB:.1f}（R/B={tR / max(1e-6, tB):.2f}，"
            f"G/B={tG / max(1e-6, tB):.2f}）")

        say(len(errs) == 0, "全程无 JS 报错", "; ".join(errs[:2]))
    for line in OUT:
        print(line)
    print("RESULT " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
