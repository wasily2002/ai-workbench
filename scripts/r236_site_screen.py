# -*- coding: utf-8 -*-
r"""R236 取证：工作台主页屏改成「点自己的飞船才展开」，默认收起；底部提示条不再压住任务/观测面板。

用户原话：
  1)「这个应该是点击我自己的飞船才显示，默认不显示」—— 那块屏之前一进宇宙页就挂在
     相机右前方 3.6 m，挡住航线（截图 1）；现在要收起，点自己的船才展开。
  2)「第二章图片都被遮挡住了」—— 底部提示条（WASD 那条）右端被「观测模式」面板压住，
     左端又贴着「任务」面板；两个都读不全。

判据：
  1) 进页面后屏是收起的（WBSite.isShown() === false，网格 parent.visible === false）
  2) 底部提示条与「任务」「观测模式」两个面板的矩形**零重叠**
  3) 点自己的飞船 → 屏展开（真派发一次鼠标点击，不是直接调 toggle）
  4) 再点一次自己的船 → 收起
  5) 点空处 / 点卡片外的地方不会误展开
  6) 展开后点卡片按钮仍然打开工作台主页窗体（旧行为不回退）
  7) 无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8037"
USER, PWD = "r236demo", "r236-demo-pass"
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


STATE = """() => {
  const U = window.__uni3d, T = U.THREE, W = window.WBSite;
  const g = (typeof U.shipGroup === 'function') ? U.shipGroup() : U.shipGroup;
  const box = new T.Box3().setFromObject(g);
  const c = box.getCenter(new T.Vector3()).project(U.camera);
  const px = +((c.x * 0.5 + 0.5) * innerWidth).toFixed(1);
  const py = +((0.5 - c.y * 0.5) * innerHeight).toFixed(1);
  const rect = (s) => { const el = document.querySelector(s); if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)}; };
  let planeVis = null;
  U.scene.traverse(o => { if (o.isMesh && o.geometry && o.geometry.parameters &&
      o.geometry.parameters.width === 1.5 && o.geometry.parameters.height === 0.845) planeVis = o.parent.visible; });
  return {shown: W.isShown(), planeVis, shipPx: [px, py],
          missions: rect('.missions'), lodtip: rect('.lodtip'), hint: rect('.hint'),
          hintText: (document.querySelector('.hint') || {}).innerText || '',
          hintTip: (document.getElementById('siteScreenHint') || {}).style.display || ''};
}"""


def overlap(a, b):
    if not a or not b:
        return 0
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return max(0, w) * max(0, h)


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r236") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe3d.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.WBSite && window.__uni3d.targets().length >= 0",
                             timeout=90000)
        pg.wait_for_timeout(6000)
        pg.evaluate("""() => { const U = window.__uni3d;
            U.ship.vx = 0; U.ship.vz = 0; U.ship.vy = 0; U.cam.dist = 300; }""")
        pg.wait_for_timeout(2500)

        st = pg.evaluate(STATE)
        say(st["shown"] is False and st["planeVis"] is False,
            "进页面默认收起：屏不可见", {"isShown": st["shown"], "planeVis": st["planeVis"]})
        s.shot("a-default-hidden")

        o1, o2 = overlap(st["hint"], st["missions"]), overlap(st["hint"], st["lodtip"])
        say(o1 == 0 and o2 == 0, "底部提示条不再压住「任务」/「观测模式」面板",
            {"overlap_missions": o1, "overlap_lodtip": o2,
             "hint": st["hint"], "missions": st["missions"], "lodtip": st["lodtip"]})
        say("WASD" in st["hintText"] and "我的游戏" in st["hintText"],
            "提示条整句读得全（没有被面板截断）", st["hintText"][:60])

        # 点自己的飞船：真派发一次点击
        px, py = st["shipPx"]
        pg.mouse.click(px, py)
        pg.wait_for_timeout(700)
        st2 = pg.evaluate(STATE)
        say(st2["shown"] is True and st2["planeVis"] is True,
            "点自己的飞船 → 屏展开", {"shipPx": [px, py], "isShown": st2["shown"]})
        say(st2["hintTip"] == "none", "展开后那句「点自己的飞船」提示自动撤掉")
        s.shot("b-click-ship")

        # 再点一次自己的船：收起
        pg.mouse.click(px, py)
        pg.wait_for_timeout(700)
        st3 = pg.evaluate(STATE)
        say(st3["shown"] is False and st3["planeVis"] is False, "再点一次自己的船 → 收起")

        # 点空处不误展开
        pg.mouse.click(300, 500)
        pg.wait_for_timeout(500)
        say(pg.evaluate("() => window.WBSite.isShown()") is False, "点空白处不会误展开")

        # 展开后点卡片：仍然打开工作台主页窗体
        pg.mouse.click(px, py)
        pg.wait_for_timeout(600)
        card = pg.evaluate("""() => { const U = window.__uni3d, T = U.THREE;
            let m = null; U.scene.traverse(o => { if (o.isMesh && o.geometry && o.geometry.parameters &&
              o.geometry.parameters.width === 1.5) m = o; });
            const c = new T.Box3().setFromObject(m).getCenter(new T.Vector3()).project(U.camera);
            return [ +((c.x*0.5+0.5)*innerWidth).toFixed(1), +((0.5-c.y*0.5)*innerHeight).toFixed(1) ]; }""")
        pg.mouse.click(card[0], card[1])
        pg.wait_for_timeout(1200)
        opened = pg.evaluate("""() => document.querySelectorAll('.wbframe,iframe').length > 0 ||
            !!document.querySelector('[class*="win"]')""")
        say(pg.evaluate("() => window.WBSite.isShown()") is True and opened,
            "展开后点卡片按钮仍能打开工作台主页（旧行为没回退）", {"opened": opened})
        s.shot("c-opened-home")

        say(not errs, "全程无 JS 报错", str(errs[:2]))

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "screenshots" / "r236-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
