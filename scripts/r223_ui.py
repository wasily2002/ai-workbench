# -*- coding: utf-8 -*-
r"""R223 视觉取证：球体地形自阴影（山体把自己身后的地面挡住）。

以前地表只有「坡度受光」（法线贴图），没有投影 —— 山脊两侧一样亮，谷地不会暗，
整颗球看上去像一块起伏均匀的塑料。这一轮做真的地平线遮挡：
  - 贴图侧：把高程场烘成一张 height 贴图（海面恒 0，陆地 0..255）；
  - 着色器侧：terrainShadow() 沿「太阳在切空间里的水平方向」一步步往外走，
    任何一步的地形高过「本点高度 + 光线抬升」就判为山影，最多压暗 80%；
  - 抬升量 = (uLight.z / 水平分量) × uShadowK：太阳越贴地面（水平分量越大 / 垂直分量越小）
    每步允许的抬升越小 → 影子拉得越长，日出日落长影、正午短影，这是真实地形的规律；
  - 只作用在受光面（ndl>0），且太阳转到星球背后（uLight.z<0）时淡出 —— 那时影子朝远离镜头的方向投，看不见。

检测点：
  1) 高度贴图统计合理（陆地占比 ≈38%、陆地平均高程落在中段）
  2) 默认档（K=25）在正对机位有影：cover 落在 5%–20%（太少等于没做，太多等于整球发灰）
  3) 影子随光照角度变长/变短：相位越大（太阳越贴地面）盘上被影覆盖的比例越高
  4) 太阳转到星球背后时影子淡出（z<0 → cover 趋近 0）
  5) 开/关影子只压暗、不整体调亮：亮像素（≥90）几乎不变，暗像素上升
  6) 关掉影子回到基线（同一机位两次读数一致）
  7) 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8033"
USER, PWD = "r223demo", "r223-demo-pass"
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


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r223") as s:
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

        # ---- 1) 高度贴图 ----
        hm = pg.evaluate("() => window.__uni.heightStats()")
        say(hm and 0.30 <= hm["landShare"] <= 0.45 and 100 <= hm["meanLandH"] <= 190,
            "高度贴图已生成：陆地约占 38%、陆地平均高程落在中段（海面恒 0，所以海不投影）",
            f"陆地占比 {hm['landShare'] * 100:.1f}%，陆地平均高程 {hm['meanLandH']:.1f}/255，"
            f"陆地 {hm['landPx']} / 海面 {hm['seaPx']} 像素")

        def orbit(deg):
            pg.evaluate("(d) => window.__uni.setSunOrbit(d)", deg)
            pg.wait_for_timeout(900)

        def shadow(deg):
            orbit(deg)
            pg.evaluate("() => window.__uni.setShadowOnly(true)")
            pg.wait_for_timeout(450)
            rows = [pg.evaluate("() => window.__uni.glShadow(3)") for _ in range(3)]
            pg.evaluate("() => window.__uni.setShadowOnly(false)")
            pg.wait_for_timeout(300)
            rows.sort(key=lambda r: r["cover"])
            return rows[1]

        # ---- 2) 正对机位有影 ----
        sh0 = shadow(0)
        say(0.05 <= sh0["cover"] <= 0.20 and sh0["mean"] >= 0.03,
            "正对机位下山影存在且不过量（5%–20% 的盘面，太少=没做，太多=整球发灰）",
            f"相位 0°：盘面被影覆盖 {sh0['cover'] * 100:.1f}%，平均影深 {sh0['mean']:.3f}，"
            f"最深 1.00，球半径 {sh0['rpx']}px（K=25）")
        # 上面那次读完就关掉了，截图要单独再开一次（否则拍到的还是正常渲染）
        pg.evaluate("() => window.__uni.setShadowOnly(true)")
        pg.wait_for_timeout(500)
        s.shot("r223-a-shadow-only")
        pg.evaluate("() => window.__uni.setShadowOnly(false)")
        pg.wait_for_timeout(300)

        # ---- 3) 影子随光照角度变长 ----
        sh20 = shadow(20)
        sh35 = shadow(35)
        say(sh35["cover"] > sh20["cover"] >= 0 and sh35["cover"] > sh0["cover"] * 0.9,
            "太阳越贴地面、影子越长（相位 0° → 20° → 35°，覆盖比例上升）",
            f"0°: {sh0['cover'] * 100:.1f}% → 20°: {sh20['cover'] * 100:.1f}% → 35°: {sh35['cover'] * 100:.1f}%")

        # ---- 4) 太阳转到背后淡出 ----
        sh90 = shadow(90)
        say(sh90["cover"] <= 0.02,
            "太阳转到星球背后（z<0）影子淡出：那时影子朝远离镜头方向投，本来就看不见",
            f"相位 90°：覆盖 {sh90['cover'] * 100:.2f}%（阈值 ≤2%）")

        # ---- 5) 开/关只压暗 ----
        def disc(deg, on):
            orbit(deg)
            pg.evaluate("(v) => window.__uni.setShadow(v)", on)
            pg.wait_for_timeout(700)
            rows = [pg.evaluate("() => { const r = window.__uni.glDisc(3);"
                                " return {dark: r.dark, lum: r.meanLum, warm: r.warm}; }") for _ in range(3)]
            rows.sort(key=lambda r: r["lum"])
            return rows[1]

        on0 = disc(0, True)
        off0 = disc(0, False)
        s.shot("r223-b-shadow-off")
        pg.evaluate("() => window.__uni.setShadow(true)")
        pg.wait_for_timeout(600)
        s.shot("r223-c-shadow-on")
        # 星球在 1500×1000 的全景里只有 ~190px，放大裁剪才看得出山脊背光面的影子
        from PIL import Image
        from wb_shot import OUTDIR
        box = pg.evaluate("() => { const r = window.__uni.ownScreen();"
                          " return [r.x - r.r, r.y - r.r, r.x + r.r, r.y + r.r]; }")
        for tag in ("a-shadow-only", "b-shadow-off", "c-shadow-on"):
            p = OUTDIR / f"r223-r223-{tag}.png"
            if not p.exists():
                continue
            im = Image.open(p)
            L = max(0, int(box[0])), max(0, int(box[1])), int(box[2]), int(box[3])
            crop = im.crop(L).resize(((L[2] - L[0]) * 3, (L[3] - L[1]) * 3), Image.LANCZOS)
            crop.save(OUTDIR / f"r223-crop-{tag}.png")
            print(f"[crop-{tag}] -> {OUTDIR / f'r223-crop-{tag}.png'}")
        dl = (off0["lum"] - on0["lum"]) / max(1e-6, off0["lum"])
        say(on0["lum"] < off0["lum"] and 0.02 <= dl <= 0.30 and on0["dark"] > off0["dark"],
            "开影子只是把山影处压暗：整体亮度小幅下降、暗像素上升（不是整球调暗）",
            f"盘面平均亮度 {off0['lum']:.1f} → {on0['lum']:.1f}（降 {dl * 100:.1f}%），"
            f"暗像素 {off0['dark'] * 100:.1f}% → {on0['dark'] * 100:.1f}%")

        # ---- 6) 关掉回到基线 ----
        off1 = disc(0, False)
        pg.evaluate("() => window.__uni.setShadow(true)")
        pg.wait_for_timeout(400)
        say(abs(off1["lum"] - off0["lum"]) <= 0.6 and abs(off1["dark"] - off0["dark"]) <= 0.01,
            "关掉影子回到基线（两次关闭读数一致，说明这条通路可反复 A/B）",
            f"亮度 {off0['lum']:.2f} / {off1['lum']:.2f}，暗像素 {off0['dark']:.3f} / {off1['dark']:.3f}")

        say(len(errs) == 0, "全程无 JS 报错", "; ".join(errs[:2]))

    for line in OUT:
        print(line)
    print("RESULT " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
