# -*- coding: utf-8 -*-
r"""R216 视觉取证：星云的前后分层（前层气体遮挡远景星、近景亮星不受影响）。

检测点：
  - 星云密度图可用，浓星云（alpha>0.5）与云外（<0.04）都有足够采样星
  - 嵌在浓星云里的远景星「对比度」下降（前层气体把它吞进去）
  - 云外远景星对比度不变
  - 云里没有星的空白处，天空本身被前层气体提亮
  - 压在云前面的近景亮星对比度不变
  - 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8026"
USER, PWD = "r216demo", "r216-demo-pass"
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


def mean(a):
    return sum(a) / max(1, len(a))


# 每个采样点返回 [峰值亮度, 局部背景亮度]：背景取半径 9–13 px 环上 16 个点的中位数（不受邻星污染）
SAMPLE_JS = r"""
(pts) => {
  const c = document.getElementById('space'), g = c.getContext('2d');
  const W = c.width, H = c.height;
  const im = g.getImageData(0, 0, W, H).data;
  const L = (x, y) => {
    const i = (y * W + x) * 4;
    return 0.2126 * im[i] + 0.7152 * im[i + 1] + 0.0722 * im[i + 2];
  };
  return pts.map(([x, y]) => {
    let peak = 0;
    for (let dy = -4; dy <= 4; dy++) {
      const yy = Math.round(y) + dy;
      if (yy < 1 || yy >= H - 1) continue;
      for (let dx = -4; dx <= 4; dx++) {
        const xx = Math.round(x) + dx;
        if (xx < 1 || xx >= W - 1) continue;
        const l = L(xx, yy);
        if (l > peak) peak = l;
      }
    }
    const ring = [];
    for (let a = 0; a < 16; a++) {
      const t = a / 16 * Math.PI * 2;
      for (const rr of [9, 11, 13]) {
        const xx = Math.round(x + Math.cos(t) * rr), yy = Math.round(y + Math.sin(t) * rr);
        if (xx < 1 || yy < 1 || xx >= W - 1 || yy >= H - 1) continue;
        ring.push(L(xx, yy));
      }
    }
    ring.sort((p, q) => p - q);
    const bg = ring.length ? ring[ring.length >> 1] : 0;
    return [peak, bg];
  });
}
"""


def contrast(samples):
    """单颗星的相对对比度：峰值相对它周围背景高出多少（背景被前层气体提亮 → 对比度下降）"""
    return [(p - b) / max(6.0, b) for p, b in samples if p > 30]


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r216") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = false;
                               c.x = 0; c.y = 0; c.zoom = 0.6; }""")
        pg.evaluate("() => window.__uni.freezeTwinkle(true)")
        pg.evaluate("() => window.__uni.setScan(false)")   # 扫描脉冲会扫过整幅画、随机提亮像素
        pg.wait_for_timeout(1200)

        nb = pg.evaluate("() => window.__uni.nebStats()")
        say(nb and nb["sd"] > 5.0 and nb["cover"] > 0.10,
            "星云密度图可用（有起伏、有覆盖）",
            f"mean={nb['mean']} sd={nb['sd']} cover={nb['cover']} alpha={nb['alpha']}")

        pr = pg.evaluate("() => window.__uni.nebProbe()")
        dense = pr["dense"]
        clear = pr["clear"]
        nearp = pr["near"]
        empty = pr["empty"]
        qq = pr["q"]
        say(len(dense) >= 12 and len(clear) >= 12,
            "取到浓星云里的远景星 / 云外远景星采样点",
            f"dense={len(dense)} clear={len(clear)} near={len(nearp)} empty={len(empty)} "
            f"（密度分位 hi={qq['hi']} lo={qq['lo']} top={qq['top']}）")

        on_dense = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in dense])
        on_clear = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in clear])
        on_near = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in nearp]) if nearp else []
        s.shot("r216-a-nebula-front")

        pg.evaluate("() => window.__uni.setNebFront(false)")
        pg.wait_for_timeout(900)
        off_dense = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in dense])
        off_clear = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in clear])
        off_near = pg.evaluate(SAMPLE_JS, [[p[0], p[1]] for p in nearp]) if nearp else []
        s.shot("r216-b-nebula-back-only")

        # 空白处天空亮度（前层气体开 / 关）
        EMPTY_JS = r"""
        (pts) => {
          const c = document.getElementById('space'), g = c.getContext('2d');
          const im = g.getImageData(0, 0, c.width, c.height).data;
          const W = c.width;
          return pts.map(([x, y]) => {
            let s = 0, n = 0;
            for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
              const i = ((Math.round(y) + dy) * W + (Math.round(x) + dx)) * 4;
              s += 0.2126 * im[i] + 0.7152 * im[i + 1] + 0.0722 * im[i + 2]; n++;
            }
            return s / n;
          });
        }
        """
        e_off = pg.evaluate(EMPTY_JS, [[p[0], p[1]] for p in empty]) if empty else []
        pg.evaluate("() => window.__uni.setNebFront(true)")
        pg.wait_for_timeout(900)
        e_on = pg.evaluate(EMPTY_JS, [[p[0], p[1]] for p in empty]) if empty else []
        s.shot("r216-c-sky-with-front")

        # 主指标（差分口径，抗单颗噪声）：只取「足够亮、前后都能量到」的星，
        # 比较「云里」与「云外」两组在开/关前层气体时的峰值亮度中位数比。
        def bright_pairs(on, off, floor=35.0):
            return [(a[0], b[0]) for a, b in zip(on, off) if a[0] > floor and b[0] > floor]

        dp = bright_pairs(on_dense, off_dense)
        cp = bright_pairs(on_clear, off_clear)
        say(len(dp) >= 8 and len(cp) >= 8, "云里 / 云外各有足够多可比的亮星",
            f"dense={len(dp)} clear={len(cp)}")
        if len(dp) >= 8 and len(cp) >= 8:
            rd = sorted(a / b for a, b in dp)
            rc = sorted(a / b for a, b in cp)
            md, mc = rd[len(rd) // 2], rc[len(rc) // 2]
            say(abs(mc - 1.0) < 0.03, "云外远景星几乎不受前层气体影响（遮挡是局部的）",
                f"云外峰值比中位数 {mc:.3f}（{len(cp)} 颗）")
            say(md < mc - 0.02, "嵌在浓星云里的远景星被前层气体遮淡（隔着气体看）",
                f"云里 {md:.3f} vs 云外 {mc:.3f}（{len(dp)} 颗）")

        bgs = sorted(a[1] / b[1] for a, b in zip(on_dense, off_dense) if b[1] > 1.0)
        if bgs:
            say(bgs[len(bgs) // 2] > 1.05, "云里的星周围天光被提亮（前层气体自己在发光）",
                f"局部背景亮度比中位数 {bgs[len(bgs) // 2]:.3f}")

        if e_on and e_off:
            lift = mean([a / max(1.0, b) for a, b in zip(e_on, e_off)])
            say(lift > 1.05, "云里没有星的空白处被前层气体提亮（气体自己在发光）",
                f"开/关天光比 {lift:.3f}（{len(e_on)} 点）")

        if on_near and off_near:
            # 近景亮星在星云之前，它的「亮度」不该被前层气体改动（背景变亮是气体本身，属于对的）
            npairs = [(a[0], b[0]) for a, b in zip(on_near, off_near) if b[0] > 40]
            if npairs:
                nratio = mean([a / b for a, b in npairs])
                say(nratio > 0.97, "压在云前面的近景亮星亮度不受影响（画在前层气体之后）",
                    f"开/关峰值亮度比 {nratio:.3f}（{len(npairs)} 颗）")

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
