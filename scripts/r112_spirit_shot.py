"""R112：精灵对话的证据截图。

打开世界 → 调 window.__wbSpirit.handle() 走一遍「规划」→ 点「就这么做」→ 截「结果」。
产物：shot112-plan.png / shot112-result.png / 控制台打印状态与数据集。
用法：python scripts/r112_spirit_shot.py <cdp_port> [chain] [text]
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = os.environ.get("WB_SHOT_DIR") or r"D:\wbshots\shots"


class CDP:
    def __init__(self, ws):
        self.ws, self.mid = ws, 0

    async def send(self, method, params=None):
        self.mid += 1
        await self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == self.mid:
                return m

    async def drain(self, secs):
        end = time.time() + secs
        while True:
            left = end - time.time()
            if left <= 0:
                return
            try:
                await asyncio.wait_for(self.ws.recv(), timeout=left)
            except asyncio.TimeoutError:
                return

    async def shot(self, path):
        r = await self.send("Page.captureScreenshot", {"format": "png"})
        b64 = r.get("result", {}).get("data")
        if not b64:
            print("shot failed", r)
            return False
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        print("->", path)
        return True


async def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9951
    chain = sys.argv[2] if len(sys.argv) > 2 else "cockpit"
    text = sys.argv[3] if len(sys.argv) > 3 else "亮一点，树少一点，给我一辆红色的车"
    paths = {"cockpit": "?drive=1&land=1&cam=1&pause=1",
             "street": "?drive=1&land=1&pause=1",
             "fly": "?fly=1&land=1&pause=1"}
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    prof = OUT + "\\cdp-sp-" + str(int(time.time()))
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                             "--window-size=1600,900", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(80):
            try:
                for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2)):
                    if t.get("type") == "page":
                        ws_url = t["webSocketDebuggerUrl"]
                if ws_url:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        async with websockets.connect(ws_url, max_size=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable"):
                await c.send(m)
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.0)
            await c.send("Runtime.evaluate", {
                "expression": f"localStorage.setItem('wb_token',{json.dumps(tok)});"
                              f"localStorage.removeItem('wb:world:delta:v1');'ok'",
                "returnByValue": True})
            url = BASE + "/hud/universe3d.html" + paths.get(chain, paths["cockpit"]) + "&tier=high"
            await c.send("Page.navigate", {"url": url})
            await c.drain(30)
            r = await c.send("Runtime.evaluate", {
                "expression": "(() => { if (!window.__wbSpirit) return 'no-spirit';"
                              "window.__wbSpirit.open(true); return 'ok'; })()",
                "returnByValue": True})
            print("open:", r.get("result", {}).get("result", {}).get("value"))
            await c.drain(1.0)
            r = await c.send("Runtime.evaluate", {
                "expression": f"(() => {{ window.__wbSpirit.handle({json.dumps(text)});"
                              f" return window.__wbSpirit.state(); }})()",
                "returnByValue": True})
            print("state after handle:", r.get("result", {}).get("result", {}).get("value"))
            await c.drain(2.2)
            await c.shot(OUT + "\\shot112-plan.png")
            r = await c.send("Runtime.evaluate", {
                "expression": "(() => { const b = document.querySelector('.plan .pbtn.primary');"
                              "if (!b) return 'no-plan'; b.click(); return 'clicked'; })()",
                "returnByValue": True})
            print("confirm:", r.get("result", {}).get("result", {}).get("value"))
            # R114：精灵进入「执行态」的那一帧（光柱 + 底部刻度环 + 状态标签）
            await c.drain(1.2)
            await c.send("Runtime.evaluate", {"expression": "window.__wbSpirit.open(false)", "returnByValue": True})
            await c.drain(0.4)
            await c.shot(OUT + "\\shot114-work.png")
            await c.send("Runtime.evaluate", {"expression": "window.__wbSpirit.open(true)", "returnByValue": True})
            await c.drain(4.5)
            await c.shot(OUT + "\\shot112-result.png")
            r = await c.send("Runtime.evaluate", {
                "expression": "JSON.stringify({ state: window.__wbSpirit.state(),"
                              " delta: window.__wbSpirit.delta(),"
                              " log: window.__wbSpirit.log().map(x => x.label + '=' + JSON.stringify(x.value)),"
                              " cars: window.__wbSpirit.cars(),"
                              " items: window.__wbSpirit.items(),"
                              " blds: window.__wbSpirit.blds(),"
                              " treeCount: window.__uni3d && window.__uni3d.surfaceTree ? 0 : undefined })",
                "returnByValue": True})
            print("data:", r.get("result", {}).get("result", {}).get("value"))
            r = await c.send("Runtime.evaluate", {
                "expression": "JSON.stringify(window.__wbSiteDbg || null)", "returnByValue": True})
            print("site:", r.get("result", {}).get("result", {}).get("value"))
            r = await c.send("Runtime.evaluate", {
                "expression": "(document.getElementById('spiritFeed')||{}).innerText || ''",
                "returnByValue": True})
            print("feed:", (r.get("result", {}).get("result", {}).get("value") or "")[-500:])
            # R117：第二轮指令 —— 改「已有那一件」（改楼高 / 改车色），验证世界数据集能改不能只加。
            edit_text = os.environ.get("WB_EDIT_TEXT")
            if edit_text:
                r = await c.send("Runtime.evaluate", {
                    "expression": f"(() => {{ window.__wbSpirit.handle({json.dumps(edit_text)});"
                                  f" return 'sent'; }})()",
                    "returnByValue": True})
                await c.drain(2.4)
                await c.shot(OUT + "\\shot117-edit-plan.png")
                r = await c.send("Runtime.evaluate", {
                    "expression": "(() => { const all = document.querySelectorAll('.plan .pbtn.primary');"
                                  "if (!all.length) return 'no-plan'; all[all.length - 1].click(); return 'clicked'; })()",
                    "returnByValue": True})
                print("edit confirm:", r.get("result", {}).get("result", {}).get("value"))
                await c.drain(5.0)
                await c.shot(OUT + "\\shot117-edit-result.png")
                r = await c.send("Runtime.evaluate", {
                    "expression": "JSON.stringify({ state: window.__wbSpirit.state(),"
                                  " log: window.__wbSpirit.log().map(x => x.label + '=' + JSON.stringify(x.value)),"
                                  " blds: window.__wbSpirit.blds(),"
                                  " cars: window.__wbSpirit.cars() })",
                    "returnByValue": True})
                print("edit data:", r.get("result", {}).get("result", {}).get("value"))
                r = await c.send("Runtime.evaluate", {
                    "expression": "(document.getElementById('spiritFeed')||{}).innerText || ''",
                    "returnByValue": True})
                print("edit feed:", (r.get("result", {}).get("result", {}).get("value") or "")[-400:])
            # R115：撤销一步 —— 精灵之前只能加不能撤。这里真走一次接口并截图留证。
            r = await c.send("Runtime.evaluate", {
                "expression": "(() => { const out = [];"
                              " for (let i = 0; i < 2; i++) out.push(window.__wbSpirit.undo().msg);"
                              " return JSON.stringify({ msgs: out, delta: window.__wbSpirit.delta(),"
                              " blds: window.__wbSpirit.blds().length,"
                              " items: window.__wbSpirit.items().length,"
                              " cars: window.__wbSpirit.cars().length }); })()",
                "returnByValue": True})
            print("undo:", r.get("result", {}).get("result", {}).get("value"))
            await c.drain(1.6)
            await c.shot(OUT + "\\shot115-undo.png")
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
