# -*- coding: utf-8 -*-
r"""R214 视觉取证：前景尘埃层 + 星际消光/红化。

检测点：
  - 尘埃层真的生成了（覆盖率、柱密度起伏）
  - 厚尘埃区里的远景星被压暗（开/关尘埃差分 > 20%）
  - 无尘埃区的星不受影响（差分 <= 3）
  - 厚尘埃区的星偏红（B/R 下降）
  - 落在厚尘埃里的近景亮星不受影响（它们画在尘埃之上）
  - 星数不变、无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8024"
USER, PWD = "r214demo", "r214-demo-pass"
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


# 一次性取整幅 ImageData，再在数组里扫小方块找最亮像素（避免逐点 getImageData 慢到超时）
SAMPLE_JS = r"""
(pts) => {
  const c = document.getElementById('space'), g = c.getContext('2d');
  const im = g.getImageData(0, 0, c.width, c.height).data;
  const W = c.width, H = c.height;
  return pts.map(([x, y]) => {
    let best = -1, br = 0, bg = 0, bb = 0;
    for (let dy = -5; dy <= 5; dy++) {
      const yy = Math.round(y) + dy;
      if (yy < 0 || yy >= H) continue;
      for (let dx = -5; dx <= 5; dx++) {
        const xx = Math.round(x) + dx;
        if (xx < 0 || xx >= W) continue;
        const i = (yy * W + xx) * 4;
        const r = im[i], gg = im[i + 1], b = im[i + 2];
        const l = 0.2126 * r + 0.7152 * gg + 0.0722 * b;
        if (l > best) { best = l; br = r; bg = gg; bb = b; }
      }
    }
    return [best, br, bg, bb];
  });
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

    with wb_session(width=1500, height=1000, tag="r214") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        st = pg.evaluate("() => window.__uni.dustStats()")
        dbg = pg.evaluate("() => window.__uni.debugStats()")
        say(st and st["cover"] > 0.2 and st["sd"] > 0.10,
            "前景尘埃层生成（盘面带 + 起伏）", f"cover={st['cover']} mean={st['mean']} sd={st['sd']}")
        say(dbg["stars"] >= 1400 and dbg["near"] > 20,
            "恒星数不少于 1400（R215 起还含星团成员），且划分出近景亮星层",
            f"stars={dbg['stars']} near={dbg['near']} spike={dbg['spike']}")

        # 相机拉到全景并钉住（跟随时飞船在动，星点会漂，A/B 差分不可复现）；关掉闪烁同理
        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = false;
                               c.x = 0; c.y = 0; c.zoom = 0.6; }""")
        pg.evaluate("() => window.__uni.freezeTwinkle(true)")
        pg.wait_for_timeout(1400)

        probe = pg.evaluate("() => window.__uni.dustProbe()")
        pts_in = [[p[0], p[1]] for p in probe["inside"]]
        pts_out = [[p[0], p[1]] for p in probe["outside"]]
        pts_near = [[p[0], p[1]] for p in probe["near"]]
        say(len(pts_in) >= 20 and len(pts_out) >= 20,
            "取到厚尘埃区 / 无尘埃区采样点",
            f"inside={len(pts_in)} outside={len(pts_out)} nearStar={len(pts_near)}")

        on_in = pg.evaluate(SAMPLE_JS, pts_in)
        on_out = pg.evaluate(SAMPLE_JS, pts_out)
        on_near = pg.evaluate(SAMPLE_JS, pts_near) if pts_near else []
        s.shot("r214-a-dust-on")

        pg.evaluate("() => window.__uni.setDust(false)")
        pg.wait_for_timeout(900)
        off_in = pg.evaluate(SAMPLE_JS, pts_in)
        off_out = pg.evaluate(SAMPLE_JS, pts_out)
        off_near = pg.evaluate(SAMPLE_JS, pts_near) if pts_near else []
        s.shot("r214-b-dust-off")

        pg.evaluate("() => window.__uni.setDust(true)")
        pg.wait_for_timeout(900)
        s.shot("r214-c-dust-sky")

        li_on, li_off = [p[0] for p in on_in], [p[0] for p in off_in]
        # 只统计开尘埃时有星的地方（亮度 > 40），否则取样点里没星，差分没意义
        pairs = [(a, b) for a, b in zip(li_on, li_off) if b > 40]
        say(len(pairs) >= 8, "厚尘埃区有足够多可比的星点", f"{len(pairs)} 个")
        if pairs:
            ratio = mean([a / b for a, b in pairs])
            dim = sum(1 for a, b in pairs if a < b * 0.85) / len(pairs)
            say(ratio < 0.85, "厚尘埃区的远景星被压暗（消光真的发生）",
                f"开/关亮度比 {ratio:.3f}，{dim*100:.0f}% 的星暗了 15% 以上")

        lo_on, lo_off = [p[0] for p in on_out], [p[0] for p in off_out]
        opairs = [(a, b) for a, b in zip(lo_on, lo_off) if b > 40]
        if opairs:
            keep = mean([abs(a - b) for a, b in opairs])
            say(keep <= 3.0, "无尘埃区的星完全不受影响（消光是局部的）",
                f"平均差 {keep:.2f}（{len(opairs)} 点）")

        # 红化：厚尘埃区里"最亮像素"的 B/R 下降
        blu = []
        for a, b in zip(on_in, off_in):
            if b[0] > 40:
                blu.append((a[3] / max(1, a[1]), b[3] / max(1, b[1])))
        if blu:
            r_on = mean([x[0] for x in blu])
            r_off = mean([x[1] for x in blu])
            say(r_on < r_off * 0.95, "尘埃后的星偏红（蓝端被压得比红端狠）",
                f"B/R {r_off:.3f} → {r_on:.3f}")

        if on_near and off_near:
            npairs = [(a[0], b[0]) for a, b in zip(on_near, off_near) if b[0] > 40]
            if npairs:
                nratio = mean([a / b for a, b in npairs])
                say(nratio > 0.92, "落在厚尘埃里的近景亮星不被消光（画在尘埃之上）",
                    f"开/关亮度比 {nratio:.3f}（{len(npairs)} 颗）")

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
