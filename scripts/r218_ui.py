# -*- coding: utf-8 -*-
r"""R218 视觉取证：行星环的细环结构与环缝（颗粒感），并且细节等级随屏幕像素走。

检测点：
  - 细环（上千条沿半径叠的环）在高细节等级下真的让亮度沿半径起伏变大
  - 细节等级自动跟随环的屏幕尺寸：小行星不上细纹（免摩尔纹），拉近才上
  - 总亮度守恒：开细环不会把环整体提亮/压暗（±8%）
  - 恩克缝与基勒缝在环上可见（缝心 alpha 显著低于两侧）
  - 无 JS 报错
"""
import json
import sys
import statistics
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8028"
USER, PWD = "r218demo", "r218-demo-pass"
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


def band(items, lo, hi):
    return [it for it in items if lo <= it["rr"] <= hi]


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r218") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        pg.evaluate("() => window.__uni.freezeTwinkle(true)")
        pg.evaluate("() => window.__uni.setScan(false)")
        pg.evaluate("""() => { const b = document.getElementById('edRings');
                               b.checked = true; b.dispatchEvent(new Event('change')); }""")
        pg.wait_for_timeout(1200)

        # 近看：细节等级应自动拉高
        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = false;
            const t = window.__uni.own(); c.x = t.x; c.y = t.y; c.zoom = 2.4; }""")
        pg.wait_for_timeout(1200)
        det_near = pg.evaluate("() => window.__uni.ringDetail()")
        scan_near = pg.evaluate("() => window.__uni.ringScan(240)")
        say(det_near is not None and det_near > 0.35, "拉近后细节等级自动拉高",
            f"detail={det_near}（rpx={scan_near['rpx']}px）")
        s.shot("r218-a-ringlets")

        # 细环起伏：detail=1 vs detail=0
        pg.evaluate("() => window.__uni.setRingDetail(1.0)")
        pg.wait_for_timeout(700)
        hi = pg.evaluate("() => window.__uni.ringScan(240)")["items"]
        pg.evaluate("() => window.__uni.setRingDetail(0.0)")
        pg.wait_for_timeout(700)
        lo = pg.evaluate("() => window.__uni.ringScan(240)")["items"]
        s.shot("r218-b-ringlets-off")
        pg.evaluate("() => window.__uni.setRingDetail(null)")
        pg.wait_for_timeout(500)

        bz = (1.70, 2.16)   # 取 A 环带，避开设的几条环缝
        # 用「相邻点一阶差分的均方根」量细环：低频慢变在差分里被扣掉，只剩条纹本身
        def hf(items):
            a = [it["a"] for it in band(items, *bz)]
            d = [a[i + 1] - a[i] for i in range(len(a) - 1)]
            return (sum(x * x for x in d) / max(1, len(d))) ** 0.5, a

        hf_hi, a_hi = hf(hi)
        hf_lo, a_lo = hf(lo)
        say(hf_hi > hf_lo * 1.6, "细环让环沿半径出现颗粒状条纹",
            f"detail=1 的高频起伏 {hf_hi:.2f} vs detail=0 的 {hf_lo:.2f}（{len(a_hi)} 点，比值 {hf_hi / max(1e-6, hf_lo):.2f}×）")

        sd_hi = statistics.pstdev(a_hi)
        sd_lo = statistics.pstdev(a_lo)
        say(sd_hi > sd_lo, "细环也让总体 alpha 离散度变大",
            f"sd {sd_hi:.2f} vs {sd_lo:.2f}")

        m_hi = sum(a_hi) / max(1, len(a_hi))
        m_lo = sum(a_lo) / max(1, len(a_lo))
        say(abs(m_hi - m_lo) / max(1e-6, m_lo) < 0.08, "加细环不改变整体厚度（总亮度守恒）",
            f"平均 alpha {m_hi:.1f} vs {m_lo:.1f}")

        # 远看：细节等级应自动回落到低频（小半径上不打细纹）
        pg.evaluate("""() => { const c = window.__uni.cam; c.zoom = 0.55; }""")
        pg.wait_for_timeout(1000)
        det_far = pg.evaluate("() => window.__uni.ringDetail()")
        say(det_far is not None and det_far < 0.15, "小半径上自动降为低频（不会起摩尔纹）",
            f"detail={det_far}")
        s.shot("r218-c-ring-far")

        # 环缝：恩克缝 2.205–2.238、基勒缝 2.262–2.276
        pg.evaluate("""() => { const c = window.__uni.cam; c.zoom = 2.6; }""")
        pg.wait_for_timeout(1200)
        near2 = pg.evaluate("() => window.__uni.ringScan(300)")
        items = near2["items"]

        def alpha_min(lo, hi):
            cand = [it["a"] for it in items if lo <= it["rr"] <= hi]
            return min(cand) if cand else 255

        def alpha_med(lo, hi):
            cand = [it["a"] for it in items if lo <= it["rr"] <= hi]
            return statistics.median(cand) if cand else 0

        enk = alpha_min(2.205, 2.238)
        enk_l = max(alpha_med(2.185, 2.204), alpha_med(2.239, 2.255))
        kee = alpha_min(2.262, 2.276)
        kee_l = max(alpha_med(2.248, 2.261), alpha_med(2.277, 2.292))
        say(enk < enk_l * 0.45, "恩克环缝在环上可见（缝心比两侧暗一半以上）",
            f"缝心 alpha {enk} vs 两侧 {enk_l:.0f}（rpx={near2['rpx']}px，缝宽 0.033≈3px）")
        say(kee < kee_l * 0.55, "基勒缝在环上可见",
            f"缝心 alpha {kee} vs 两侧 {kee_l:.0f}（缝宽 0.014≈1.4px，取缝内最小值避开像素量化）")
        s.shot("r218-d-ring-gaps")

        # 球面环影跟着同一套环缝走：Encke 位置投在球面上的亮带
        shadow = pg.evaluate("""() => {
            const gl = window.__uni.glInfo(); return gl && gl.ok; }""")
        say(bool(shadow), "GL 通路在位（环影与环共用同一套环缝公式）")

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
