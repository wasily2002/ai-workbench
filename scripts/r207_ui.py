# -*- coding: utf-8 -*-
r"""R207 界面取证：点「租借校验」→ 对端真写 8 MB 分片、读回一致、折扣升到 60%。

需要两个真进程（都在本机、共享同一 WB_PLANET_NODE_SECRET）：
  8014 被测工作台   WORKBENCH_WORKSPACE=D:\wbshots\r207uiws
  8015 对端节点     WORKBENCH_WORKSPACE=D:\wbshots\r207uiwu  WB_PLANET_NODE_ID=wb-node-ui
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

WS = r"D:\wbshots\r207uiws"
BASE = "http://127.0.0.1:8014"
NODE = "http://127.0.0.1:8015"
USER, PWD = "r207demo", "r207-demo-pass"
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

    with wb_session(width=1500, height=1000, tag="r207") as s:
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

        wid = pg.evaluate("() => window.__uni.editor.state().spec.world_id")
        cap0 = get(f"/api/planet/capacity?world_id={wid}", token)["capacity"]["storage_bytes"]
        stor0 = pg.inner_text("#capStorage")

        # ---- 接入节点 + 真握手 ----
        NODEID = "wb-node-ui-%d" % int(time.time())
        pg.fill("#edNodeId", NODEID)
        pg.fill("#edNodeEndpoint", NODE)
        pg.click("#edAddNode")
        pg.wait_for_timeout(2500)
        row = pg.locator("#edSources .pack", has_text=NODEID).inner_text()
        say("未验证" in row, "新接入节点先标「未验证」", row.replace("\n", " ")[:70])

        pg.locator("#edSources .pack", has_text=NODEID).locator("button", has_text="真握手").click()
        pg.wait_for_function(
            "(id) => Array.from(document.querySelectorAll('#edSources .pack')).some("
            "e => e.textContent.includes(id) && e.textContent.includes('已握手'))", arg=NODEID, timeout=40000)
        pg.wait_for_timeout(600)
        row1 = pg.locator("#edSources .pack", has_text=NODEID).inner_text()
        say("已握手" in row1 and "未租借" in row1, "握手后明确标「已握手 · 未租借」（不冒充已租借）",
            row1.replace("\n", " ")[:90])
        cap1 = get(f"/api/planet/capacity?world_id={wid}", token)["capacity"]["storage_bytes"]
        say(cap1 > cap0, "握手后容量变大", f"{cap0/1024**3:.1f} GB → {cap1/1024**3:.1f} GB")
        s.shot("r207-a-verified-unleased")

        # ---- 真租借 ----
        pg.locator("#edSources .pack", has_text=NODEID).locator("button", has_text="租借校验").click()
        pg.wait_for_function(
            "(id) => Array.from(document.querySelectorAll('#edSources .pack')).some("
            "e => e.textContent.includes(id) && e.textContent.includes('已租借'))", arg=NODEID, timeout=60000)
        pg.wait_for_timeout(800)
        row2 = pg.locator("#edSources .pack", has_text=NODEID).inner_text()
        say("已租借" in row2 and "✓" in row2, "租借通过后标「已租借 ✓」", row2.replace("\n", " ")[:120])
        say("读回一致" in row2, "界面写明「读回一致」（哈希校验过）", row2.replace("\n", " ")[:160])
        say("上行" in row2 and "下行" in row2, "显示真实写入/读回吞吐", row2.replace("\n", " ")[:160])
        say("对端剩余" in row2, "显示对端自己报的磁盘剩余（容量封顶依据）", row2.replace("\n", " ")[:160])
        s.shot("r207-b-node-leased")

        cap2 = get(f"/api/planet/capacity?world_id={wid}", token)["capacity"]["storage_bytes"]
        stor2 = pg.inner_text("#capStorage")
        say(cap2 > cap1, "租借后容量比只握手时更多（45% → 60%）",
            f"{cap1/1024**3:.2f} GB → {cap2/1024**3:.2f} GB")
        say(stor2 != stor0, "顶部容量条跟着变", f"{stor0} → {stor2}")
        ev = pg.inner_text("#events")
        say("真租借" in ev or "租借" in ev, "事件流记下租借结果", ev.replace("\n", " ")[-90:])
        s.shot("r207-c-capacity-leased")

        # ---- 状态可查：lease_ok 落到接口 ----
        srcs = get(f"/api/planet/capacity?world_id={wid}", token)["sources"]
        me = [x for x in srcs if (x.get("node_id") or "") == NODEID][0]
        say(bool(me.get("lease_ok")) and me.get("leased_bytes") == 8 * 1024 ** 2,
            "接口层 lease_ok=1、leased_bytes=8 MiB",
            f'leased={me.get("leased_bytes", 0)/1024**2:.0f} MiB')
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
