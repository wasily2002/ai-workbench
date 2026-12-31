# -*- coding: utf-8 -*-
r"""R215 视觉取证：星团（球状 + 疏散）。

检测点：
  - 4 个星团都生成了，成员数在预期区间
  - 球状星团核心面密度显著高于外圈（不是均匀撒点）
  - 球状星团核心面密度远高于场星密度
  - 球状星团成员在画布上确实偏红（B/R < 1），疏散星团偏蓝（B/R > 1）
  - 星团外晕存在：团心半径 0.25R 内的亮度高于同一位置关掉星团后的亮度
  - 相机移动时星团整体平移、不散架（成员相对团心的散布保持）
  - 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8025"
USER, PWD = "r215demo", "r215-demo-pass"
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


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r215") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2200)

        # 相机钉住 + 关闪烁：星团密度和颜色的测量不能掺进视差/明暗抖动
        pg.evaluate("""() => { const c = window.__uni.cam; c.follow = false;
                               c.x = 0; c.y = 0; c.zoom = 0.6; }""")
        pg.evaluate("() => window.__uni.freezeTwinkle(true)")
        pg.wait_for_timeout(1200)

        cs = pg.evaluate("() => window.__uni.clusterStats()")
        cl = cs["clusters"]
        say(len(cl) == 4, "生成了 4 个星团（2 球状 + 2 疏散）",
            "; ".join(f"{c['kind']}:{c['n']}颗/R={c['R']:.0f}px" for c in cl))
        glob = [c for c in cl if c["kind"] == "glob"]
        opn = [c for c in cl if c["kind"] == "open"]
        say(len(glob) == 2 and len(opn) == 2 and all(c["n"] >= 240 for c in glob) and all(c["n"] >= 45 for c in opn),
            "成员数符合星团规模（球状多、疏散少）",
            f"glob={[c['n'] for c in glob]} open={[c['n'] for c in opn]}")

        g_ratio = [c["ratio"] for c in glob]
        say(min(g_ratio) > 2.0, "球状星团核心密度显著高于外圈（真聚集，不是均匀撒点）",
            "核心/外圈密度比 " + " / ".join(f"{r:.2f}" for r in g_ratio))

        core_vs_field = [c["coreDens"] / max(1e-9, cs["fieldDens"]) for c in glob]
        say(min(core_vs_field) > 8.0, "球状星团核心密度远高于场星",
            "核心/场星 密度比 " + " / ".join(f"{r:.1f}×" for r in core_vs_field) +
            f"（场星 {cs['fieldDens']:.4f}/px²）")

        # 颜色：读画布真实像素
        col = pg.evaluate("() => window.__uni.clusterColorProbe()")
        gbr = [c["br"] for c in col if c["kind"] == "glob" and c["hit"] >= 20]
        obr = [c["br"] for c in col if c["kind"] == "open" and c["hit"] >= 10]
        say(gbr and max(gbr) < 1.0, "球状星团成员在画布上确实偏红（B/R < 1）",
            " / ".join(f"{r:.3f}" for r in gbr))
        say(obr and min(obr) > 1.0, "疏散星团成员确实偏蓝（B/R > 1）",
            " / ".join(f"{r:.3f}" for r in obr))

        # 外晕：团心附近亮度 > 关掉外晕时（同机位、同星点）
        CORE_JS = r"""
        (pts) => {
          const c = document.getElementById('space'), g = c.getContext('2d');
          const im = g.getImageData(0, 0, c.width, c.height).data;
          const W = c.width, H = c.height;
          return pts.map(([x, y]) => {
            let best = 0;
            for (let dy = -4; dy <= 4; dy++) {
              const yy = Math.round(y) + dy;
              if (yy < 0 || yy >= H) continue;
              for (let dx = -4; dx <= 4; dx++) {
                const xx = Math.round(x) + dx;
                if (xx < 0 || xx >= W) continue;
                const i = (yy * W + xx) * 4;
                const l = 0.2126 * im[i] + 0.7152 * im[i + 1] + 0.0722 * im[i + 2];
                if (l > best) best = l;
              }
            }
            return best;
          });
        }
        """
        pts = [[c["cx"], c["cy"]] for c in glob]   # 团心本身没有星，只有外晕
        haze_on = pg.evaluate(CORE_JS, pts)
        pg.evaluate("() => window.__uni.setClusterHaze(false)")
        pg.wait_for_timeout(700)
        haze_off = pg.evaluate(CORE_JS, pts)
        pg.evaluate("() => window.__uni.setClusterHaze(true)")
        pg.wait_for_timeout(700)
        s.shot("r215-a-clusters")

        pairs = [(a, b) for a, b in zip(haze_on, haze_off) if b > 0]
        say(pairs and mean([a / b for a, b in pairs]) > 1.12,
            "球状星团有外晕（团心比只有星点时更亮）",
            " / ".join(f"{a:.0f}:{b:.0f}" for a, b in pairs))

        # 视差：相机横移后，成员相对团心的散布不变（整团一起走，不会散架）
        before = pg.evaluate("() => window.__uni.clusterStats().clusters[0].R")
        pg.evaluate("() => { const c = window.__uni.cam; c.x = 260; }")
        pg.wait_for_timeout(900)
        after = pg.evaluate("() => window.__uni.clusterStats().clusters[0].R")
        say(abs(after - before) < 0.5, "星团随相机整体平移（半径不变 = 成员绑定同一视差层）",
            f"R {before:.1f} → {after:.1f}px")
        s.shot("r215-b-cluster-parallax")

        # 特写：把镜头压到第一个球状星团上（星点像素尺寸不随 zoom 变，靠平移把它挪到画面中心）
        pg.evaluate("""() => {
            const cs = window.__uni.clusterStats().clusters[0];
            const c = window.__uni.cam; c.follow = false;
            const W = document.getElementById('space').width, H = document.getElementById('space').height;
            c.x = (cs.cx - W / 2) / 0.06; c.y = (cs.cy - H / 2) / 0.06; c.zoom = 0.35;
        }""")
        pg.wait_for_timeout(1200)
        s.shot("r215-c-globular-closeup")

        # 全景（默认视口），给验收用
        pg.evaluate("() => { const c = window.__uni.cam; c.x = 0; c.y = 0; c.zoom = 0.6; }")
        pg.wait_for_timeout(1000)
        s.shot("r215-d-sky")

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
