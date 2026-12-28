# -*- coding: utf-8 -*-
r"""R205 界面取证：宇宙页「我的星球 · 外观与尺寸」。

只允许改自己那颗星；半径/网格按真实尺寸算，超出本机能力当场红字 + 保存不可点。
跑在**临时库**服务上（8014，`D:\wbshots\r205uiws`）：
    $env:WORKBENCH_WORKSPACE='D:\wbshots\r205uiws'; $env:WB_CHUNKVEC='0'; $env:ALLOW_X_USER_ID='true'
    .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8014
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r205uiws"
BASE = "http://127.0.0.1:8014"
USER, PWD = "r205demo", "r205-demo-pass"
OUT, ok_all = [], True

os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def get(path, token=None):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, headers=h)
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


PIXEL_JS = """(() => {
  const u = window.__uni, T = u.own();
  if (!T) return null;
  const cv = document.getElementById('space');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = window.innerWidth, H = window.innerHeight;
  const c = Math.cos(u.cam.rot), s = Math.sin(u.cam.rot);
  const dx = (T.x - u.cam.x) * u.cam.zoom, dy = (T.y - u.cam.y) * u.cam.zoom;
  const px = dx * c - dy * s + W / 2, py = dx * s + dy * c + H / 2;
  const d = cv.getContext('2d').getImageData(Math.round(px * dpr), Math.round(py * dpr), 1, 1).data;
  return {rgb: [d[0], d[1], d[2]], screen: [Math.round(px), Math.round(py)],
          r: Math.round(T.r), realRadius: T.realRadius, app: T.app};
})()"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r205") as s:
        pg = s.page
        pg.on("pageerror", lambda e: print("PAGEERROR>>>", e))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2500)

        st = pg.evaluate("() => window.__uni.editor.state()")
        say(bool(st and st["spec"]), "宇宙页加载到「我的星球」规格", str(st and st["spec"] and st["spec"]["radius_m"]))
        say(pg.locator("#planetEditor").count() == 1, "外观与尺寸面板已在页面上")

        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(1800)
        say(pg.locator("#planetEditor.show").count() == 1, "面板打开（点自己的星球 / 调试句柄）")
        v1 = pg.inner_text("#edVerdict")
        say("在能力内" in v1, "默认规格（800km@1km）判为「在能力内」", v1.replace("\n", " ")[:80])
        capst = pg.inner_text("#capStorage")
        say("GB" in capst or "TB" in capst, "容量条显示实测可用存储", capst)
        say("cell/s" in pg.inner_text("#capCompute"), "容量条显示实测算力")
        s.shot("r205-a-editor-ok")

        # 越界：最大半径 + 10m 网格
        pg.evaluate("""() => {
          const r = document.getElementById('edRadius'); r.value = 1000;
          r.dispatchEvent(new Event('input', {bubbles:true}));
          const c = document.getElementById('edCell'); c.value = '10';
          c.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        pg.wait_for_timeout(2200)
        v2 = pg.inner_text("#edVerdict")
        say("超出本机能力" in v2, "6371km@10m 判为「超出本机能力」", v2.replace("\n", " ")[:110])
        say("不能保存" in v2, "红字写明不能保存")
        say(pg.evaluate("() => document.getElementById('edSave').disabled"), "越界时保存按钮不可点")
        say(pg.locator("#edPacks .pack").count() >= 1, "给出按缺口算的扩容包",
            str(pg.locator("#edPacks .pack").count()))
        s.shot("r205-b-reject-over")

        # 保存会走服务端硬拒（前端禁用只是第一道）
        prev_r = st["spec"]["radius_m"]
        pg.evaluate("() => { const b = document.getElementById('edSave'); b.disabled = false; b.click(); }")
        pg.wait_for_timeout(2500)
        st2 = pg.evaluate("() => window.__uni.editor.state()")
        say(abs(st2["spec"]["radius_m"] - prev_r) < 100, "服务端硬拒：库里半径没被改（仍是原规格）",
            f'{prev_r:.0f} -> {st2["spec"]["radius_m"]:.0f}')
        say("拒绝" in pg.inner_text("#events") or "超出" in pg.inner_text("#events"), "事件流记下被拒")

        # 回到能力内 + 改外观
        pg.evaluate("""() => {
          const r = document.getElementById('edRadius'); r.value = 763;
          r.dispatchEvent(new Event('input', {bubbles:true}));
          const c = document.getElementById('edCell'); c.value = '1000';
          c.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        pg.wait_for_timeout(1800)
        say("在能力内" in pg.inner_text("#edVerdict"), "调回 800km@1km 后重新判为通过")

        before = pg.evaluate(PIXEL_JS)
        if before is None:
            print("DBG before=None", pg.evaluate(
                "() => ({n: window.__uni.targets().length, own: !!window.__uni.own(),"
                " flags: window.__uni.targets().map(t => [t.kind, !!t.isDefault, t.name])})"))
        pg.evaluate("""() => {
          const h = document.getElementById('edHue'); h.value = 26; h.dispatchEvent(new Event('input', {bubbles:true}));
          const i = document.getElementById('edIce'); i.value = 55; i.dispatchEvent(new Event('input', {bubbles:true}));
          const g = document.getElementById('edRings'); g.checked = true; g.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        pg.wait_for_timeout(1200)
        after = pg.evaluate(PIXEL_JS)
        say(after["app"]["hue"] == 26 and after["app"]["rings"] is True, "外观参数即时生效到星球对象",
            str(after["app"]))
        say(before["rgb"] != after["rgb"] and after["rgb"][0] > after["rgb"][2],
            "星球像素真的变暖色（hue 26 → R>B）", f"{before['rgb']} → {after['rgb']}")

        pg.click("#edSave")
        pg.wait_for_timeout(2200)
        st3 = pg.evaluate("() => window.__uni.editor.state()")
        say(st3["spec"]["appearance"]["hue"] == 26 and st3["spec"]["appearance"]["rings"] is True,
            "保存成功且外观落库", str(st3["spec"]["appearance"]))
        say("已保存" in pg.inner_text("#toast") or "已保存" in pg.inner_text("#events"), "有保存成功提示")
        s.shot("r205-c-appearance-saved")

        # 买云包 → 容量真变大（扩容区默认折叠，先展开）
        pg.evaluate("() => { const d = document.querySelector('#planetEditor details.fold'); if (d) d.open = true; }")
        pg.wait_for_timeout(300)
        c0 = pg.inner_text("#capStorage")
        pg.locator("#edBuyList .pack button").first.click()
        pg.wait_for_timeout(2600)
        c1 = pg.inner_text("#capStorage")
        say(c0 != c1, "买云扩展包后可用存储变大", f"{c0} → {c1}")

        # 联邦节点
        pg.fill("#edNodeId", "peer-r205")
        pg.fill("#edNodeGb", "800")
        pg.click("#edAddNode")
        pg.wait_for_timeout(2600)
        c2 = pg.inner_text("#capStorage")
        say(c1 != c2, "接入联邦节点后可用存储再变大", f"{c1} → {c2}")
        txt_ev = pg.inner_text("#events")
        say("联邦" in txt_ev, "事件流记录联邦节点接入")
        pg.evaluate("() => { const p = document.getElementById('planetEditor'); if (p) p.scrollTop = 0; }")
        pg.wait_for_timeout(400)
        s.shot("r205-d-capacity-grown")

        spec_api = get("/api/planet/spec?world_id=" + st3["spec"]["world_id"], token)
        say(abs(spec_api["spec"]["radius_m"] - st3["spec"]["radius_m"]) < 1
            and spec_api["spec"]["appearance"]["hue"] == 26,
            "接口侧读回同一份规格（页面与库一致）",
            f"R={spec_api['spec']['radius_m']:.0f}m " + json.dumps(spec_api["spec"]["appearance"], ensure_ascii=False))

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
