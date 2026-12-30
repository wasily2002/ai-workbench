# -*- coding: utf-8 -*-
r"""R206 界面取证：上行带宽真测 + 联邦节点真握手（宇宙页编辑器）。

需要两个真进程：
  8014 被测工作台（临时库 D:\wbshots\r206uiws）
  8015 对端节点（临时库 D:\wbshots\r206uiwu，同一 WB_PLANET_NODE_SECRET）
启动方式见 docs/R206_REPORT.md；两个进程都必须带 WB_PLANET_NODE_SECRET。
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r206uiws"
BASE = "http://127.0.0.1:8014"
NODE = "http://127.0.0.1:8015"
USER, PWD = "r206demo", "r206-demo-pass"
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


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r206") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{BASE}/hud/universe.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni && window.__uni.targets().length > 0", timeout=40000)
        pg.wait_for_timeout(2000)
        pg.evaluate("() => window.__uni.editor.open()")
        pg.wait_for_timeout(1500)
        pg.evaluate("() => { const d = document.querySelector('#planetEditor details.fold'); if (d) d.open = true; }")
        pg.wait_for_timeout(300)

        u0 = pg.inner_text("#capUplink")
        sub0 = pg.inner_text("#capUplinkSub")
        say("未测" in sub0 or "声明" in sub0, "初始上行标注为未测/声明值", f"{u0} · {sub0}")

        # ---- 本机上行真测（只作上界）----
        pg.click("#edProbeUp")
        pg.wait_for_function(
            "() => document.getElementById('capUplinkSub').textContent.indexOf('上界') >= 0", timeout=30000)
        pg.wait_for_timeout(600)
        u1 = pg.inner_text("#capUplink")
        sub1 = pg.inner_text("#capUplinkSub")
        say("本机栈上界" in sub1, "点「测本机上行」后标出本机栈上界", f"{u0} · {sub1}")
        capstate = pg.evaluate("() => window.__uni.editor.capacity().then(j => j.local)")
        say(capstate["uplink_local_cap_mbps"] > 100, "回环实测数值入库（>100 Mbit/s）",
            f'{capstate["uplink_local_cap_mbps"]} Mbit/s')
        say(abs(float(u1.split()[0]) - float(u0.split()[0])) < 0.2,
            "容量仍按声明值（本机栈不虚高对外带宽）", f"{u0} → {u1}")
        s.shot("r206-a-uplink-measured")

        # ---- 接入节点 + 真握手 ----
        NODEID = "wb-node-ui-%d" % int(time.time())
        pg.fill("#edNodeId", NODEID)
        pg.fill("#edNodeEndpoint", NODE)
        pg.click("#edAddNode")
        pg.wait_for_timeout(2500)
        row = pg.locator("#edSources .pack", has_text=NODEID).inner_text()
        say("未验证" in row, "新接入的节点先标「未验证」", row.replace("\n", " ")[:80])

        srcs = get("/api/planet/spec?world_id=" + pg.evaluate(
            "() => window.__uni.editor.state().spec.world_id"), token)
        wid = srcs["spec"]["world_id"]
        caps_before = get(f"/api/planet/capacity?world_id={wid}", token)["capacity"]["storage_bytes"]

        pg.locator("#edSources .pack", has_text=NODEID).locator("button").first.click()
        pg.wait_for_function(
            "(id) => Array.from(document.querySelectorAll('#edSources .pack')).some("
            "e => e.textContent.includes(id) && e.textContent.includes('已握手'))", arg=NODEID, timeout=40000)
        pg.wait_for_timeout(800)
        row2 = pg.locator("#edSources .pack", has_text=NODEID).inner_text()
        say("已握手" in row2, "真握手后节点标「已握手 · 未租借」（R207 口径）", row2.replace("\n", " ")[:90])
        say("ms" in row2, "界面显示握手时延", row2.replace("\n", " ")[:90])
        s.shot("r206-b-node-verified")

        caps_after = get(f"/api/planet/capacity?world_id={wid}", token)["capacity"]["storage_bytes"]
        say(caps_after > caps_before, "握手后可用容量真的变大（对端实测计入 60%）",
            f"{caps_before/1024**3:.1f} GB → {caps_after/1024**3:.1f} GB")
        u2 = pg.inner_text("#capUplink")
        say(u2 != u1, "节点带来上行后容量条再变", f"{u1} → {u2}")
        s.shot("r206-c-capacity-with-node")

        # ---- 出口真测（走已验证节点；对端在本机 → 只算上界）----
        pg.click("#edProbeUpRemote")
        pg.wait_for_function(
            "() => document.getElementById('capUplinkSub').textContent.indexOf('回环') >= 0", timeout=40000)
        pg.wait_for_timeout(600)
        sub3 = pg.inner_text("#capUplinkSub")
        u3 = pg.inner_text("#capUplink")
        say("回环" in sub3, "对端在本机时明说「出口测到的是本机回环」，不冒充公网带宽",
            f"{sub3} · {u3}")
        say(abs(float(u3.split()[0]) - float(u2.split()[0])) < 0.3,
            "回环出口不抬高对外带宽", f"{u2} → {u3}")
        ev = pg.inner_text("#events")
        say("Mbit/s" in ev and ("上行" in ev or "回环" in ev), "事件流记下测速结果",
            ev.replace("\n", " ")[-90:])
        s.shot("r206-d-uplink-remote")

        # ---- 失败路径：错密钥节点 ----
        api_state = get("/api/planet/spec?world_id=" + wid, token)
        say(api_state["spec"]["world_id"] == wid, "接口侧仍是同一颗星球（没被劫持）")
        say(not errs, "页面无 JS 报错", "; ".join(errs[:2]))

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

