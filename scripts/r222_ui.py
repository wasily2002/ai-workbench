# -*- coding: utf-8 -*-
r"""R222 视觉取证：恒星钉在世界坐标，相机绕星球转 → 昼夜相位跟着变。

之前光向是「视空间常量」，不管怎么做都是同一片亮面：夜半球永远只剩球缘一条窄月牙
（R220 自己的报告里把这条写成已知限制）。现在 SUN_BASE 是恒星在世界里的方向，
相机方位角 sunOrbit 一转，视空间光向 (x,z) 跟着转，φ=π 时恒星到了星球背后 ——
正对镜头的大半个球面就是夜侧，整片夜大陆与城市灯光第一次能一次看全。

检测点：
  1) 默认机位零回归：sunOrbit=0 时的视空间光向与 R219 那组常数逐位相同
  2) sunV() 是单位向量
  3) 转到 90°：光向 z 变负（进入看夜侧的一半）
  4) 转到 180°：z 最负，侧向分量只剩 +x
  5) 整盘暗像素占比随相位单调上涨（昼侧 → 侧向 → 夜侧）
  6) 夜侧范围扩大后，城市灯光落在像素里（A/B 差分覆盖的像素数随之变多）
  7) 键盘 ] / [ 各转 10°
  8) 右键拖拽转相位，左键拖拽只平移相机不动相位
  9) 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8032"
USER, PWD = "r222demo", "r222-demo-pass"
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


def lum(d):
    return d[0] * 0.2126 + d[1] * 0.7152 + d[2] * 0.0722


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r222") as s:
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

        def orbit(deg):
            pg.evaluate("(d) => window.__uni.setSunOrbit(d)", deg)
            pg.wait_for_timeout(900)

        # ---- 1) 零回归 ----
        orbit(0)
        info0 = pg.evaluate("() => window.__uni.sunInfo()")
        drift = max(abs(info0["raw"][0] + 0.570), abs(info0["raw"][1] - 0.494), abs(info0["raw"][2] - 0.550))
        say(info0["deg"] == 0 and drift <= 0.002,
            "默认机位零回归：光向与 R219 那组常数一致（不是又调了一遍画面）",
            f"raw={info0['raw']}（旧常数 [-0.570,0.494,0.550]），最大偏差 {drift:.4f}，side={info0['side']}")

        # ---- 2) 单位化 ----
        mag = sum(v * v for v in info0["unit"]) ** 0.5
        say(abs(mag - 1) <= 0.002, "光向已单位化（atmoRim 的 ndl 才有意义）", f"|unit|={mag:.4f}")

        # ---- 3) 90° ----
        orbit(90)
        info90 = pg.evaluate("() => window.__uni.sunInfo()")
        say(info90["deg"] == 90 and info90["raw"][2] < -0.50 and info90["side"] == "night",
            "相机转到 90°：光向深度变负，进入看夜侧的一半",
            f"raw={info90['raw']}（x 从 -0.57 转到 -0.55、z 从 +0.55 转到 -0.57），side={info90['side']}")

        # ---- 4) 180° ----
        orbit(180)
        info180 = pg.evaluate("() => window.__uni.sunInfo()")
        say(info180["deg"] == 180 and info180["raw"][0] > 0.55 and info180["raw"][2] <= -0.549,
            "转到 180°：恒星正在星球背后，正对镜头的就是夜半球",
            f"raw={info180['raw']}，相位高度 {info180['phaseAlt']}°，side={info180['side']}")

        # ---- 5) 整盘暗像素占比随相位上涨 ----
        def stats(reps=3):
            rows = [pg.evaluate("() => window.__uni.discStats(3)") for _ in range(reps)]
            rows.sort(key=lambda r: r["dark"])
            return rows[len(rows) // 2]

        orbit(0)
        d0 = stats()
        s.shot("r222-a-day-side")
        orbit(90)
        d90 = stats()
        s.shot("r222-b-quarter")
        orbit(180)
        d180 = stats()
        s.shot("r222-c-night-side")
        say(d0["dark"] < 0.55 and d90["dark"] >= 0.70 and d180["dark"] >= 0.70
            and d0["bright"] >= 0.18 and d180["bright"] <= 0.06 and d180["bright"] <= d0["bright"] * 0.35,
            "整盘受光面从「大半个盘」缩到「球缘一条」：亮面占比塌下去、暗面占比抬上来",
            f"暗像素 昼侧 {d0['dark'] * 100:.1f}% → 侧向 {d90['dark'] * 100:.1f}% → 夜侧 {d180['dark'] * 100:.1f}%；"
            f"亮像素(≥90) {d0['bright'] * 100:.1f}% → {d90['bright'] * 100:.1f}% → {d180['bright'] * 100:.1f}%；"
            f"球半径 {d180['r']}px，{d180['n']} 个采样点")

        # ---- 6) 夜灯落在整片夜侧（暖色像素占比，GL 离屏画布） ----
        # 不在逐像素做 A/B：GL 画布的边长逐帧在 480/488/512/520 之间取整变化（sc = 2r/px 反算），
        # 采样格子跟着漂，同一设置两帧就能差出 27% 像素。暖色像素「占比」与格子无关，才稳。
        def warm(deg, lights):
            orbit(deg)
            pg.evaluate("(on) => window.__uni.setNightLights(on)", lights)
            pg.wait_for_timeout(700)
            rows = [pg.evaluate("() => { const r = window.__uni.glDisc(3);"
                                " return {warm: r.warm, n: r.n, dark: r.dark}; }") for _ in range(3)]
            rows.sort(key=lambda r: r["warm"])
            return rows[1]

        degs = [0, 90, 120, 180]
        on = {d: warm(d, True) for d in degs}
        off = {d: warm(d, False) for d in degs}
        orbit(120)
        s.shot("r222-d-night-lights")
        gate_ok = all(off[d]["warm"] <= 0.002 for d in degs)
        peak = max(on[d]["warm"] for d in degs)
        say(gate_ok and peak >= 0.03 and peak >= on[0]["warm"] * 2.0,
            "夜侧范围变大后城市灯光铺开（暖色像素占比按相位提高，白天侧严格不点灯）",
            "开灯/关灯的暖色占比 "
            + "，".join(f"{d}°: {on[d]['warm'] * 100:.2f}% / {off[d]['warm'] * 100:.2f}%" for d in degs)
            + f"（峰值/昼侧 = {peak / max(1e-6, on[0]['warm']):.1f}×，"
              f"采样点 {on[90]['n']}，暗像素 {on[90]['dark'] * 100:.1f}%）")

        # ---- 7) 键盘 ] / [ ----
        orbit(0)
        pg.evaluate("() => window.__uni.canvas.focus && window.__uni.canvas.focus()")
        pg.keyboard.press("BracketRight")
        pg.wait_for_timeout(500)
        k1 = pg.evaluate("() => window.__uni.sunInfo()['deg']")
        pg.keyboard.press("BracketLeft")
        pg.wait_for_timeout(500)
        k0 = pg.evaluate("() => window.__uni.sunInfo()['deg']")
        say(abs(k1 - 10) < 0.01 and abs(k0) < 0.01, "键盘 ] / [ 各转 10° 且可回到原位",
            f"0 → {k1}° → {k0}°")

        # ---- 8) 右键拖拽转相位、左键只平移 ----
        orbit(0)
        box = pg.evaluate("""() => { const r = window.__uni.canvas.getBoundingClientRect();
                                   return {x: r.x, y: r.y, w: r.width, h: r.height}; }""")
        cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
        cam_before = pg.evaluate("() => [window.__uni.cam.x, window.__uni.cam.y]")
        pg.mouse.move(cx, cy)
        pg.mouse.down(button="right")
        for k in range(1, 9):
            pg.mouse.move(cx + k * 30, cy)
        pg.mouse.up(button="right")
        pg.wait_for_timeout(500)
        r_deg = pg.evaluate("() => window.__uni.sunInfo()['deg']")
        cam_after = pg.evaluate("() => [window.__uni.cam.x, window.__uni.cam.y]")
        say(abs(r_deg) > 20 and cam_before == cam_after,
            "右键横向拖拽 = 绕星球转相位，相机本身不位移",
            f"方位角 0 → {r_deg}°，cam={cam_after}（拖拽前 {cam_before}）")

        orbit(0)
        pg.mouse.move(cx, cy)
        pg.mouse.down(button="left")
        for k in range(1, 6):
            pg.mouse.move(cx + k * 24, cy + k * 8)
        pg.mouse.up(button="left")
        pg.wait_for_timeout(500)
        l_deg = pg.evaluate("() => window.__uni.sunInfo()['deg']")
        cam_moved = pg.evaluate("() => [window.__uni.cam.x, window.__uni.cam.y]")
        say(abs(l_deg) < 0.01 and cam_moved != cam_before,
            "左键拖拽仍是平移画面，不碰相位",
            f"方位角仍 {l_deg}°，cam 从 {cam_before} 移到 {cam_moved}")

        say(len(errs) == 0, "全程无 JS 报错", "; ".join(errs[:2]))

    for line in OUT:
        print(line)
    print("RESULT " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
