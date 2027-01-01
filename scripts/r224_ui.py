# -*- coding: utf-8 -*-
r"""R224 取证：宇宙页（3D）飞船左右转向方向 + 雷达箭头朝向。

用户原话：「飞船的左右飞行方向反了」。
判据（全部按同一套坐标约定，不靠手感）：
  F = (sin h, 0, cos h) 是船头方向；相机在船尾，视线沿 F；
  屏幕右向 R = (cos yaw, −sin yaw)，yaw = h + π ⇒ R = (−cos h, 0, sin h)；
  dF/dh = −R ⇒ h 增大 = 机头在屏幕里向左偏。
检测点：
  1) 按 A/← 时 h 增大、按 D/→ 时 h 减小
  2) 按 A 之后船头尖在屏幕上落到船体左侧（投影 x 小于船体中心 x），按 D 之后落到右侧
  3) 雷达（北朝上俯视图）的船头箭头像素质心方向与 (sin h, cos h) 同向（点积 > 0.85）
  4) 无 JS 报错
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8034").rstrip("/")
USER, PWD = "r224demo", "r224-demo-pass"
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


PROBE = """() => {
  const U = window.__uni3d, T = U.THREE;
  const cam = window.__wbView.camera;
  const h = U.ship.heading;
  const cx = U.ship.x, cz = U.ship.z;
  const W = innerWidth, Hh = innerHeight;
  const px = (v) => +((v.x * 0.5 + 0.5) * W).toFixed(2);
  const body = px(new T.Vector3(cx, 4, cz).project(cam));
  const nose = px(new T.Vector3(cx + 80 * Math.sin(h), 4, cz + 80 * Math.cos(h)).project(cam));
  // 雷达箭头：三角形「底边宽、尖窄」。重心在距底边 1/3 高处，所以「离重心最远的那个像素」
  // 一定是尖（尖到重心 = 2/3 高 > 底角到重心），不用管箭头转到哪个角度。
  const r = document.getElementById('radar');
  const dw = r.width, dh = r.height;
  const img = r.getContext('2d').getImageData(0, 0, dw, dh).data;
  const cc = dw / 2, px2 = [];
  for (let y = Math.max(0, Math.floor(cc - 18)); y <= Math.min(dh - 1, Math.ceil(cc + 18)); y++) {
    for (let x = Math.max(0, Math.floor(cc - 18)); x <= Math.min(dw - 1, Math.ceil(cc + 18)); x++) {
      const i = (y * dw + x) * 4, R = img[i], G = img[i + 1], B = img[i + 2], A = img[i + 3];
      if (A > 40 && R > 170 && G > 200 && B - R > 18) px2.push([x, y]);
    }
  }
  let dot = 0, arrowPx = px2.length, apex = [0, 0];
  if (px2.length >= 8) {
    const mx = px2.reduce((s, p) => s + p[0], 0) / px2.length;
    const my = px2.reduce((s, p) => s + p[1], 0) / px2.length;
    let far = null, fd = -1;
    for (const p of px2) {
      const dd = Math.hypot(p[0] - mx, p[1] - my);
      if (dd > fd) { fd = dd; far = p; }
    }
    const vx = far[0] - mx, vy = far[1] - my, vl = Math.hypot(vx, vy) || 1;
    dot = (vx * Math.sin(h) + vy * Math.cos(h)) / vl;
    apex = [+vx.toFixed(2), +vy.toFixed(2)];
  }
  return { heading: +h.toFixed(4), turn: +(U.ship.turn || 0).toFixed(4),
           body: body, nose: nose, noseDx: +(nose - body).toFixed(2),
           arrowPx: arrowPx, arrowDot: +dot.toFixed(3), arrowApex: apex,
           camYaw: +U.cam.yaw.toFixed(4) };
}"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r224") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe3d.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.__uni3d.targets().length > 0", timeout=90000)
        pg.wait_for_timeout(4000)
        pg.evaluate("""() => { const U = window.__uni3d;
            U.ship.vx = 0; U.ship.vz = 0; U.ship.vy = 0; U.ship.turn = 0;
            U.ship.heading = 0; U.cam.dist = 300; window.__wbCamLock = false;
            // R226 起机位默认「追尾跟转」，船头恒朝屏幕上方 → 本脚本「船头偏到左右侧」的判据会读成 0。
            // 这里要验的是**世界坐标约定**（哪边是左），不是机位行为，所以先释放成固定机位。
            if (U.setCamFollow) U.setCamFollow(false); }""")
        pg.wait_for_timeout(1000)

        def hold(key, ms, settle=900):
            pg.keyboard.down(key)
            pg.wait_for_timeout(ms)
            pg.keyboard.up(key)
            pg.wait_for_timeout(settle)

        b = pg.evaluate(PROBE)
        s.shot("r224-a-start")
        hold("KeyA", 800)
        aL = pg.evaluate(PROBE)
        s.shot("r224-b-after-left")
        hold("KeyD", 1600)
        aR = pg.evaluate(PROBE)
        s.shot("r224-c-after-right")

        dL = aL["heading"] - b["heading"]
        dR = aR["heading"] - aL["heading"]
        say(dL > 0.05, "按 A / ← 时航向按「增大」方向变化（h 增大 = 机头在屏幕里向左偏）",
            f"h {b['heading']:.3f} → {aL['heading']:.3f}（Δ {dL:+.3f} rad，"
            f"{abs(dL) * 57.3:.0f}°）")
        say(aL["noseDx"] < -5, "按住 A 之后，船头尖的投影落在船体中心的左侧",
            f"船头 − 船体屏幕 x = {aL['noseDx']:+.1f} px（按 A 前 {b['noseDx']:+.1f}）")
        say(dR < -0.05, "按 D / → 时朝反方向偏（h 减小 = 机头向右偏）",
            f"h {aL['heading']:.3f} → {aR['heading']:.3f}（Δ {dR:+.3f} rad）")
        say(aR["noseDx"] > 5, "按住 D 之后，船头尖的投影落到船体中心的右侧",
            f"船头 − 船体屏幕 x = {aR['noseDx']:+.1f} px")
        say(aL["arrowDot"] > 0.85 and aR["arrowDot"] > 0.85 and b["arrowDot"] > 0.85,
            "雷达箭头像素质心与船头方向 (sin h, cos h) 同向（原来恒为反向）",
            f"点积 起 {b['arrowDot']:+.3f} / 左后 {aL['arrowDot']:+.3f} / 右后 {aR['arrowDot']:+.3f}，"
            f"箭头像素 {b['arrowPx']} 个")
        say(not errs, "无 JS 报错", str(errs[:2]))

        # 雷达箭头四个卡点：单看一两个角度可能自洽，四个方位都过才算朝向真的对
        CARD = [(0.0, "下"), (1.5708, "右"), (3.1416, "上"), (-1.5708, "左")]
        rows, allok = [], True
        for h, want in CARD:
            pg.evaluate("(h) => { const U = window.__uni3d; U.ship.heading = h; U.ship.turn = 0; }", h)
            pg.wait_for_timeout(500)
            r = pg.evaluate(PROBE)
            got = "下" if r["arrowApex"][1] > 1.5 else ("上" if r["arrowApex"][1] < -1.5
                  else ("右" if r["arrowApex"][0] > 1.5 else "左"))
            allok = allok and got == want and r["arrowDot"] > 0.85
            rows.append(f"h={h:+.2f}→{got}(期望{want}, 点积{r['arrowDot']:+.2f})")
        say(allok, "雷达箭头四个卡点朝向全对（尖端朝船头方向，不再指船尾）", " / ".join(rows))
        for h, tag in ((1.5708, "r224-h-radar-right"), (-1.5708, "r224-i-radar-left")):
            pg.evaluate("(h) => { const U = window.__uni3d; U.ship.heading = h; U.ship.turn = 0; }", h)
            pg.wait_for_timeout(500)
            s.shot(tag)

        # 特写取证：把机位拉近，直接看机头朝哪（远机位时飞船只有 30 px，肉眼判不了方向）
        pg.evaluate("() => { const U = window.__uni3d; U.cam.dist = 110; U.ship.heading = 1.15; U.ship.turn = 0; }")
        pg.wait_for_timeout(1200)
        s.shot("r224-d-closeup-left")
        pg.evaluate("() => { const U = window.__uni3d; U.ship.heading = -1.15; U.ship.turn = 0; }")
        pg.wait_for_timeout(900)
        s.shot("r224-e-closeup-right")

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r224-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
