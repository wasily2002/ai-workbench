# -*- coding: utf-8 -*-
r"""R226 取证：宇宙页（3D）跟船机位改成「追尾跟转」。

用户原话（R224 遗留）：「跟船机位不随船头转，飞大角度时飞船会侧着飞」。
判据：
  1) 稳态下机位方位角 == 船尾方向 h+π（|err| 很小）——「船头恒朝屏幕上方」
  2) 转向过程中机位跟着转：ΔcamYaw ≈ Δh（不是船自己转、相机不动）
  3) 松手后船头尖屏幕 x 位移 ≈ 0（原来飞大角度会偏到 ±175 px，就是"侧着飞"）
  4) 转向的反馈由世界旋转承担：同一颗目标天体的屏幕 x 明显位移
  5) 拖拽 = 立刻释放成自由视角（on=false，且 err 变大）；H 归位重新接管（on=true，err 归零）
  6) 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8036"
USER, PWD = "r226demo", "r226-demo-pass"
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
  const py = (v) => +((0.5 - v.y * 0.5) * Hh).toFixed(2);   // 屏幕 y 向下为正
  const vb = new T.Vector3(cx, 4, cz).project(cam);
  const vn = new T.Vector3(cx + 80 * Math.sin(h), 4, cz + 80 * Math.cos(h)).project(cam);
  const body = px(vb), noseY = py(vn), bodyY = py(vb);
  const nose = px(vn);
  // 取一颗目标天体，作为「世界在转」的参照物（它没有自己的屏幕补偿）
  const tg = U.targets().find(t => t && t.mesh) || U.targets()[0];
  let tx = null;
  if (tg && tg.mesh) tx = px(new T.Vector3(tg.x, 0, tg.z).project(cam));
  const st = U.camFollowState ? U.camFollowState() : null;
  return { heading: +h.toFixed(4), turn: +(U.ship.turn || 0).toFixed(3), body: body, nose: nose,
           noseDx: +(nose - body).toFixed(2),
           noseDy: +(noseY - bodyY).toFixed(2),   // 负 = 船头在屏幕上更高（朝屏幕上方）
           targetX: tx,
           roll: +(U.ship.roll || 0).toFixed(3),
           camYaw: +U.cam.yaw.toFixed(4), follow: st };
}"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r226") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe3d.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.__uni3d.targets().length > 0", timeout=90000)
        pg.wait_for_timeout(4000)
        pg.evaluate("""() => { const U = window.__uni3d;
            U.ship.vx = 0; U.ship.vz = 0; U.ship.vy = 0; U.ship.turn = 0;
            U.ship.heading = 0; U.cam.dist = 300; window.__wbCamLock = false;
            U.setCamFollow(true, 0.35); }""")
        # 载入后 2.6 s 的「抵达环绕」会自己写 cam.yaw（追尾跟转让位给它），
        # 所以要等它走完再量稳态，否则量到的是环绕动画的中间态。
        pg.wait_for_timeout(3600)

        b = pg.evaluate(PROBE)
        s.shot("a-chase-init")
        say(abs(b["follow"]["err"]) < 0.05 and b["follow"]["on"],
            "抵达环绕走完后处于追尾跟转：机位方位 = 船尾方向 h+π",
            f"err {b['follow']['err']:+.4f} rad，on={b['follow']['on']}，turn={b['turn']:+.3f} rad/s")

        def hold(key, ms, settle=1200):
            pg.keyboard.down(key)
            pg.wait_for_timeout(ms)
            pg.keyboard.up(key)
            pg.wait_for_timeout(settle)

        hold("KeyA", 1200)
        aL = pg.evaluate(PROBE)
        s.shot("b-after-left")
        dH = aL["heading"] - b["heading"]
        dCam = aL["camYaw"] - b["camYaw"]
        say(dH > 0.05, "按 A 航向往增大方向变（与 R224 的坐标约定一致）",
            f"h {b['heading']:.3f} → {aL['heading']:.3f}（Δ {dH:+.3f} rad）")
        say(abs(dCam - dH) < 0.15, "机位方位角跟着航向一起转（ΔcamYaw ≈ Δh，不是船自己转、相机不动）",
            f"ΔcamYaw {dCam:+.3f} rad vs Δh {dH:+.3f} rad，差 {abs(dCam - dH):.3f}")
        say(abs(aL["follow"]["err"]) < 0.12,
            "转向后松手，机位收敛回船尾（船头恒朝屏幕上方）",
            f"err {aL['follow']['err']:+.4f} rad")
        say(abs(aL["noseDx"]) < 14,
            "左转 66° 后船头尖仍在屏幕正中（不再偏到左侧 = 不再侧着飞）",
            f"船头 − 船体屏幕 x = {aL['noseDx']:+.1f} px（R224 固定机位时是 −175 px 级别）")
        say(aL["noseDy"] < -10,
            "船头尖投影在船体中心「上方」（机位确实在船尾后方，不是从侧面看）",
            f"船头 y − 船体 y = {aL['noseDy']:+.1f} px")
        say(abs(aL["targetX"] - b["targetX"]) > 60,
            "转向的反馈由世界旋转承担：同一颗目标天体屏幕 x 明显位移",
            f"目标 x {b['targetX']:.1f} → {aL['targetX']:.1f} px")

        hold("KeyD", 2400)
        aR = pg.evaluate(PROBE)
        s.shot("c-after-right")
        dH2 = aR["heading"] - aL["heading"]
        say(dH2 < -0.05 and abs(aR["follow"]["err"]) < 0.12 and abs(aR["noseDx"]) < 14,
            "右转同理：航向减小、机位跟上、船头仍在正中",
            f"Δh {dH2:+.3f} rad，err {aR['follow']['err']:+.4f}，船头 x {aR['noseDx']:+.1f} px")

        # 机身侧倾：机位跟转后转弯在画面里会「看不见」，靠侧倾补回姿态反馈
        pg.keyboard.down("KeyA")
        pg.wait_for_timeout(700)
        bank = pg.evaluate(PROBE)
        pg.evaluate("() => { window.__uni3d.cam.dist = 110; }")
        pg.wait_for_timeout(400)
        s.shot("f-bank-left")
        pg.keyboard.up("KeyA")
        pg.wait_for_timeout(1300)
        calm = pg.evaluate(PROBE)
        s.shot("g-bank-released")
        pg.evaluate("() => { window.__uni3d.cam.dist = 300; }")
        say(bank["roll"] < -0.05,
            "左转时机身向左倾（转弯有姿态反馈，不只是画面在转）",
            f"roll {bank['roll']:+.3f} rad（{bank['roll'] * 57.3:+.0f}°，限幅 ±17°）")
        say(abs(calm["roll"]) < 0.02, "松手后机身回正", f"roll {calm['roll']:+.3f} rad")

        # 拖拽 = 自由视角：玩家想自己看，机位不能再抢
        pg.mouse.move(750, 500)
        pg.mouse.down()
        pg.mouse.move(980, 500, steps=10)
        pg.mouse.up()
        pg.wait_for_timeout(900)
        free = pg.evaluate(PROBE)
        s.shot("d-free-look")
        say(not free["follow"]["on"], "拖拽后立刻释放成自由视角（机位不再跟船尾）",
            f"on={free['follow']['on']}，err {free['follow']['err']:+.3f} rad")

        # 自由视角下继续飞，机位不该被抢回去
        hold("KeyA", 900, settle=900)
        still = pg.evaluate(PROBE)
        say(not still["follow"]["on"],
            "自由视角下继续转向，机位没有被悄悄抢回船尾",
            f"on={still['follow']['on']}，err {still['follow']['err']:+.3f} rad")

        # H 归位 = 重新接管
        pg.keyboard.press("KeyH")
        pg.wait_for_timeout(1200)
        back = pg.evaluate(PROBE)
        s.shot("e-after-h")
        say(back["follow"]["on"] and abs(back["follow"]["err"]) < 0.05,
            "按 H 归位后重新接管，机位回到船尾",
            f"on={back['follow']['on']}，err {back['follow']['err']:+.4f} rad")

        # A/B 对照：同一航向（h=1.15，机头偏左 66°）下，固定机位 vs 追尾跟转
        pg.evaluate("""() => { const U = window.__uni3d;
            U.setCamFollow(false); U.ship.heading = 1.15; U.ship.turn = 0;
            U.ship.vx = 0; U.ship.vz = 0; U.cam.dist = 110; U.cam.yaw = Math.PI; }""")
        pg.wait_for_timeout(1400)
        fixc = pg.evaluate(PROBE)
        s.shot("h-fixed-cam-sideways")
        pg.evaluate("() => { window.__uni3d.setCamFollow(true, 0.35); }")
        pg.wait_for_timeout(1800)
        chc = pg.evaluate(PROBE)
        s.shot("i-chase-same-heading")
        say(abs(fixc["noseDx"]) > 100,
            "对照（旧行为）：固定机位 + 机头偏 66° → 船真的横过来（船头横向偏到画面一侧）",
            f"船头 x {fixc['noseDx']:+.1f} px（横向偏出 400+ px = 侧着飞；"
            f"y {fixc['noseDy']:+.1f} px 主要是机位距离造成的透视，不代表朝向）")
        say(abs(chc["noseDx"]) < 8 and chc["noseDy"] < -50 and abs(chc["follow"]["err"]) < 0.05,
            "对照（新行为）：同一航向、追尾跟转 → 船头回到屏幕正中且朝上方",
            f"船头 x {chc['noseDx']:+.1f} px、y {chc['noseDy']:+.1f} px、err {chc['follow']['err']:+.4f}")

        say(not errs, "无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r226-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
