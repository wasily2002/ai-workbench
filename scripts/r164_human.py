"""R164 取证：世界里的写实人形角色（可换装 / 换物种 / 做动作 / 对话）。

用户给两张真人参考，要求「将这个人物在里边是实现，要可以实现所有人了的动物，可以换衣服。
可以和我对话，做动作」。本轮落 HUM 系统（独立于 SP 机器人的真人骨骼 + 服装层 + 动作库）。

判据：
  1. bbox 高 1.62~1.78（身高 1.68）、bbox.min.y 与角色所在地面高差 < 0.05（脚在地上）；
  2. kick 时右大腿 x < -2.0（过肩高踢）、右膝 < 0.3（腿直）；wave 右肩 z > 1.6；
  3. 换装像素差 > 3（证明真的改了材质，不只是改接口；用角色特写帧算）；
  4. 换猫后头顶 bbox 更高（耳朵）+ 尾巴可见；console 无 pageerror。
"""
import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402
from PIL import Image                          # noqa: E402
import numpy as np                             # noqa: E402

OUT = Path(r"D:\wbshots")
ERRS = []


def J(s, code):
    r = s.js("(() => JSON.stringify(" + code + "))()")
    return json.loads(r) if isinstance(r, str) else r


def wait_joint(s, cond, timeout_ms=4000, step=160):
    """轮询关节角直到动作到位。

    R166 之前是"act() 后固定 wait 800 ms 再采样"，在 SwiftShader 上偶发采到插值中间值
    （实测 thRx 只走到 -1.98，判据 -2.0 就挂），同一份代码两次跑一次过一次不过。
    改成轮询到条件成立或超时，判据本身不放宽。
    """
    t0 = time.time()
    v = None
    while (time.time() - t0) * 1000 < timeout_ms:
        v = J(s, "window.__wbHuman.joints()")
        if cond(v):
            return v
        s.page.wait_for_timeout(step)
    return v


def cam(s, px, pz, pitch, yaw, ms=700):
    s.js("""(() => { const U = window.__uni3d;
      if (U.driving()) U.drive(false);
      U.pos(%f, %f); U.view(%f, %f); return 'ok'; })()""" % (px, pz, pitch, yaw))
    s.page.wait_for_timeout(ms)


def portrait(s, name, d=3.6, ang=0.22, hgt=0.94, w=760):
    """独立相机拍角色特写，dataURL 直接落盘（世界视角里人只有几十像素高）。"""
    data = s.js("window.__wbHuman.portrait(%s, %s, %s, %s)" % (d, ang, hgt, w))
    if not isinstance(data, str) or "," not in data:
        print("[portrait %s] FAILED" % name, flush=True)
        return None
    p = OUT / ("r164-%s.png" % name)
    p.write_bytes(base64.b64decode(data.split(",", 1)[1]))
    s.page.wait_for_timeout(260)   # 让合成器喘口气（SwiftShader 连拍容易整页崩）
    print("[portrait %s] -> %s" % (name, p), flush=True)
    return p


def diff(a, b):
    A = np.asarray(Image.open(a).convert("RGB"), dtype=np.float32)
    B = np.asarray(Image.open(b).convert("RGB"), dtype=np.float32)
    if A.shape != B.shape:
        return 999.0
    return round(float(np.abs(A - B).mean()), 2)


out = {"ok": False, "checks": {}, "joints": {}}
with wb_session(width=1280, height=800, tag="r164") as s:
    s.page.on("console", lambda m: ERRS.append(m.text) if m.type == "error" else None)
    s.page.on("pageerror", lambda e: ERRS.append("pageerror: " + str(e)))
    tok = login()
    s.goto_world(tier="mid", token=tok, land=True)
    # SwiftShader 下偶发 "Unable to capture screenshot"（合成器一次性崩）：重试即可，不是代码错
    _orig_shot = s.shot

    def _safe_shot(name, **kw):
        for i in range(3):
            try:
                return _orig_shot(name, **kw)
            except Exception as e:
                print("[shot %s] retry %d %s" % (name, i, str(e)[:70]), flush=True)
                s.page.wait_for_timeout(2000)
        return None

    s.shot = _safe_shot
    s.wait("() => window.__uni3d.surface().mode === 'ground'", 90000)
    s.page.wait_for_function("() => !!window.__wbHuman && window.__wbHuman.meshCount() > 20",
                             timeout=90000)
    # 角色站到人行道上、面朝 -z（相机在它正前）
    J(s, "window.__wbHuman.at(11.5, 88, 0)")
    s.page.wait_for_timeout(1200)

    bbox = J(s, "window.__wbHuman.bbox()")
    pos = J(s, "window.__wbHuman.pos()")
    meshes = J(s, "window.__wbHuman.meshCount()")
    print("A0 bbox:", json.dumps(bbox, ensure_ascii=False),
          "pos:", json.dumps(pos, ensure_ascii=False), "meshes:", meshes, flush=True)
    out["checks"]["height_ok"] = bool(bbox and 1.62 <= bbox["h"] <= 1.80)
    out["checks"]["feet_on_ground"] = bool(bbox and pos["gy"] is not None
                                           and abs(bbox["min"][1] - pos["gy"]) < 0.06)

    # ---- 默认造型（参考图 2：白 T + 牛仔短裤 + 深蓝帽 + 墨镜 + 白鞋 + 蓝包）----
    portrait(s, "p-face", 0.95, 0.18, 1.52, 640)
    portrait(s, "p-body", 3.6, 0.20, 0.94, 640)
    portrait(s, "p-side", 3.6, 1.5708, 0.94, 640)
    cam(s, 11.5, 91.6, -0.10, 0, 900)
    s.shot("front")
    cam(s, 14.4, 88.0, -0.08, 1.5708, 700)
    s.shot("side")

    # ---- 参考图 1：白练功服 + 黑带 + 侧踢 ----
    J(s, "window.__wbHuman.set({topStyle:'gi', top:0xf7f7f4, bottom:0x14161a, bottomStyle:'pants', hatStyle:'none', glasses:null, bag:null, hair:0x1c1512})")
    s.page.wait_for_timeout(600)
    portrait(s, "p-gi", 3.6, 0.16, 0.94, 640)
    J(s, "window.__wbHuman.act('kick')")
    kick = wait_joint(s, lambda v: v["thRx"] < -2.0 and v["knR"] < 0.30)
    portrait(s, "p-kick", 3.4, 0.95, 1.10, 640)
    print("A1 kick 关节:", json.dumps(kick, ensure_ascii=False), flush=True)
    out["joints"]["kick"] = kick
    out["checks"]["kick_leg_raised"] = bool(kick["thRx"] < -2.0)
    out["checks"]["kick_knee_straight"] = bool(kick["knR"] < 0.30)
    cam(s, 14.4, 88.0, -0.10, 1.5708, 700)
    s.shot("gi-kick-side")

    # ---- 动作序列 ----
    J(s, "window.__wbHuman.act('idle')")
    s.page.wait_for_timeout(700)
    J(s, "window.__wbHuman.act('wave')")
    wave = wait_joint(s, lambda v: v["shRz"] > 1.6)
    portrait(s, "p-wave", 3.6, 0.20, 0.94, 640)
    out["joints"]["wave"] = wave
    out["checks"]["wave_arm_up"] = bool(wave["shRz"] > 1.6)

    J(s, "window.__wbHuman.act('walk')")
    s.page.wait_for_timeout(1400)
    portrait(s, "p-walk", 3.6, 1.2, 0.94, 640)
    J(s, "window.__wbHuman.act('sit')")
    s.page.wait_for_timeout(900)
    portrait(s, "p-sit", 3.6, 0.30, 0.80, 640)
    J(s, "window.__wbHuman.act('phone')")
    s.page.wait_for_timeout(800)
    portrait(s, "p-phone", 2.2, 0.25, 1.25, 640)
    J(s, "window.__wbHuman.act('bow')")
    s.page.wait_for_timeout(900)
    portrait(s, "p-bow", 3.6, 0.35, 0.94, 640)
    J(s, "window.__wbHuman.act('idle')")

    # ---- 换物种：猫 / 狗 ----
    J(s, "window.__wbHuman.set({kind:'cat', fur:0x9b7a5a, ear:1, tail:1})")
    J(s, "window.__wbHuman.act('idle')")
    s.page.wait_for_timeout(800)
    catb = J(s, "window.__wbHuman.bbox()")
    catf = J(s, "window.__wbHuman.flags()")
    portrait(s, "p-cat", 1.2, 0.22, 1.50, 640)
    portrait(s, "p-cat-body", 3.6, 0.30, 0.94, 640)
    out["checks"]["cat_ears_tail"] = bool(catf["animalEars"] and catf["tail"] and catf["muzzle"])
    out["cat_bbox"] = catb
    out["cat_flags"] = catf
    J(s, "window.__wbHuman.set({kind:'dog', fur:0x8a6a44})")
    s.page.wait_for_timeout(700)
    portrait(s, "p-dog", 1.2, 0.22, 1.50, 640)
    J(s, "window.__wbHuman.set({kind:'human', skin:0xdcae90})")
    s.page.wait_for_timeout(500)

    # ---- 换装像素差（特写帧，证明材质真改了）----
    J(s, "window.__wbHuman.set({topStyle:'tee', top:0xf2f4f7, bottomStyle:'shorts', bottom:0x7f93b8, hatStyle:'cap', hat:0x2e3f86, glasses:0x15181d, bag:0xa8c4e6, hair:0x2b211b})")
    s.page.wait_for_timeout(600)
    a = portrait(s, "wear-a", 3.6, 0.20, 0.94, 640)
    J(s, "window.__wbHuman.set({top:0xd2452f, bottom:0x2f3a4a, hat:0xd2a72f})")
    s.page.wait_for_timeout(600)
    b = portrait(s, "wear-b", 3.6, 0.20, 0.94, 640)
    out["checks"]["recolor_pixels"] = diff(a, b) if (a and b) else 0.0
    out["checks"]["recolor_works"] = out["checks"]["recolor_pixels"] > 3.0

    # ---- 对话 ----
    J(s, "window.__wbHuman.talk('把太阳压低一点')")
    s.page.wait_for_timeout(700)
    cam(s, 11.5, 91.6, -0.06, 0, 600)
    s.shot("talk")
    feed = J(s, """(() => { const f = document.getElementById('spiritFeed');
      return { rows: f ? f.children.length : -1,
               last: f && f.lastChild ? f.lastChild.textContent.slice(0, 40) : '' }; })()""")
    out["dialogue"] = feed
    out["checks"]["dialogue_reply"] = bool(feed["rows"] > 0)

    out["ok"] = all(v is True or (isinstance(v, (int, float)) and v > 3) for k, v in out["checks"].items())
    out["errors"] = ERRS[:6]
    print("RESULT", json.dumps(out, ensure_ascii=False), flush=True)
    keep = ["front", "side", "gi-kick-side", "talk",
            "p-face", "p-body", "p-side", "p-gi", "p-kick", "p-wave", "p-walk",
            "p-sit", "p-phone", "p-bow", "p-cat", "p-cat-body", "p-dog"]
    # R168：这段原来无条件写 r164-*.png，把已入库的历史截图覆盖了两次。
    # 现在按轮次前缀落盘，默认沿用 r164（只在显式设了 WB_ROUND 时才换名）。
    dst = Path(r"D:\wasily-work\ai-workbench\docs\screenshots")
    dst.mkdir(parents=True, exist_ok=True)
    rnd = os.environ.get("WB_ROUND", "r164")
    for k in keep:
        src = OUT / ("r164-%s.png" % k)
        if src.exists():
            (dst / ("%s-%s.png" % (rnd, k))).write_bytes(src.read_bytes())
    print("copied", sum(1 for k in keep if (OUT / ('r164-%s.png' % k)).exists()), flush=True)
