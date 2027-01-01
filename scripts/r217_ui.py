# -*- coding: utf-8 -*-
r"""R217 视觉取证：行星环的背光散射（前向散射 / 冲日增亮）与颜色分层。

检测点：
  - 环在长轴上可采样（左右两侧、多个半径都有像素）
  - 颜色分层：内圈偏蓝白（冰屑）、外圈偏暖灰（混进暗尘埃），B/R 内 > 外
  - 前向散射：关掉 surge 后环整体变暗（A/B 亮度比 > 1.02）
  - 卡西尼缝仍在（缝心显著比两侧环带暗）
  - 无 JS 报错

取证口径：颜色/亮度直接从 **GL 离屏画布** 读（`__uni.ringSample()`），不掺背景星与大气；
主画布只用来出图。这样 B/R 不会被黑色天空的蓝偏拉走。
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8027"
USER, PWD = "r217demo", "r217-demo-pass"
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


def lum(it):
    return 0.2126 * it["r"] + 0.7152 * it["g"] + 0.0722 * it["b"]


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r217") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        # 钉住相机到自己的星球（环要够大才量得准），关闪烁/扫描脉冲/星云前层/尘埃（都只为减少噪声）
        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = false;
            const t = window.__uni.own(); c.x = t.x; c.y = t.y; c.zoom = 2.0; }""")
        pg.evaluate("() => window.__uni.freezeTwinkle(true)")
        pg.evaluate("() => window.__uni.setScan(false)")
        # 把行星环打开（编辑器里的开关，change 会触发重画与保存前的预览）
        pg.evaluate("""() => { const b = document.getElementById('edRings');
                               b.checked = true; b.dispatchEvent(new Event('change')); }""")
        pg.wait_for_timeout(1400)

        gl = pg.evaluate("() => window.__uni.glInfo()")
        say(gl and gl["ok"], "WebGL 通路在位", f"{gl and gl['renderer']}")

        smp = pg.evaluate("() => window.__uni.ringSample()")
        items = smp["items"]
        lit = [it for it in items if it["a"] > 8]
        say(len(lit) >= 6, "环在各个半径上都有像素（GL 画布直读）",
            f"{len(lit)}/{len(items)} 个半径有环，rpx={smp['rpx']}px")
        s.shot("r217-a-ring-lit")

        # 颜色分层：内圈（1.37/1.50/1.72）vs 外圈（2.20/2.36）
        inner = [it for it in items if it["rr"] <= 1.72 and it["a"] > 8]
        outer = [it for it in items if it["rr"] >= 2.20 and it["a"] > 8]
        if inner and outer:
            br_i = sum(it["br"] for it in inner) / len(inner)
            br_o = sum(it["br"] for it in outer) / len(outer)
            rgb_i = (sum(it["r"] for it in inner) / len(inner),
                     sum(it["b"] for it in inner) / len(inner))
            rgb_o = (sum(it["r"] for it in outer) / len(outer),
                     sum(it["b"] for it in outer) / len(outer))
            say(br_i > br_o * 1.05, "环有颜色分层：内圈偏蓝白、外圈偏暖灰（混进尘埃）",
                f"内圈 B/R {br_i:.3f}（RGB {rgb_i[0]:.0f},{rgb_i[1]:.0f}） vs 外圈 {br_o:.3f}"
                f"（RGB {rgb_o[0]:.0f},{rgb_o[1]:.0f}）")

        # 卡西尼缝：1.94 缝心 vs 1.86 / 2.02 两侧
        byr = {round(it["rr"], 2): it for it in items}
        if 1.94 in byr and 1.86 in byr and 2.02 in byr:
            seam, a1, a2 = lum(byr[1.94]), lum(byr[1.86]), lum(byr[2.02])
            say(seam < min(a1, a2) * 0.75, "卡西尼缝仍在（缝心明显比两侧环带暗）",
                f"缝心 {seam:.1f} vs 内侧 {a1:.1f} / 外侧 {a2:.1f}")

        # 前向散射：关掉 surge
        pg.evaluate("() => window.__uni.setRingBack(false)")
        pg.wait_for_timeout(900)
        off = pg.evaluate("() => window.__uni.ringSample()")["items"]
        s.shot("r217-b-ring-no-surge")
        pairs = [(lum(a), lum(b)) for a, b in zip(items, off) if b["a"] > 8 and lum(b) > 3]
        if pairs:
            ratio = sum(a / b for a, b in pairs) / len(pairs)
            say(ratio > 1.02, "环有前向散射（冲日增亮）：关掉 surge 后环变暗",
                f"开/关亮度比 {ratio:.3f}（{len(pairs)} 个半径）")

        pg.evaluate("() => window.__uni.setRingBack(true)")
        pg.wait_for_timeout(900)
        s.shot("r217-c-ring-surge-on")
        back = pg.evaluate("() => window.__uni.ringSample()")["items"]
        # 再关一次，验证结论可重复（第一次采样与第二次之间环面已自转，用同批次对比）
        pg.evaluate("() => window.__uni.setRingBack(false)")
        pg.wait_for_timeout(900)
        off2 = pg.evaluate("() => window.__uni.ringSample()")["items"]
        rt = [(lum(a), lum(b)) for a, b in zip(back, off2) if b["a"] > 8 and lum(b) > 3]
        if rt:
            r2 = sum(a / b for a, b in rt) / len(rt)
            say(r2 > 1.02, "第二次开/关复测同样变暗（口径可重复）",
                f"第二次开/关亮度比 {r2:.3f}（{len(rt)} 个半径）")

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
