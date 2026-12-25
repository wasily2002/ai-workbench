"""R127：穿梭机取证 —— 跑道静置 + 空中追尾 + 引擎油门三档。

用法：python scripts\\r127_shuttle.py --port 9412
产出：D:\\wbshots\\r127-shuttle-*.png，并打印 air / 相机状态
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\tmp-wb")


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


class CDP:
    def __init__(self, ws):
        self.ws, self.mid, self.events = ws, 0, []

    async def send(self, method, params=None):
        self.mid += 1
        await self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == self.mid:
                return m
            self._ev(m)

    def _ev(self, m):
        if m.get("method") == "Runtime.exceptionThrown":
            d = m.get("params", {}).get("exceptionDetails", {})
            self.events.append((d.get("exception") or {}).get("description") or d.get("text") or "?")

    async def drain(self, sec):
        end = time.time() + sec
        while time.time() < end:
            try:
                m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=max(0.05, end - time.time())))
                self._ev(m)
            except Exception:
                break

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("result", {}).get("value")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9412)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r127-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(80):
            try:
                for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/list", timeout=2)):
                    if t.get("type") == "page":
                        ws_url = t["webSocketDebuggerUrl"]
                if ws_url:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if not ws_url:
            print("chrome CDP 没起来")
            return 2
        async with websockets.connect(ws_url, max_size=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable", "Network.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")

            async def shot(name):
                r = await c.send("Page.captureScreenshot", {"format": "png"})
                p = OUTDIR / f"r127-shuttle-{name}.png"
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            # 飞行档：起飞后在跑道上（grounded），先把 HUD 遮掉看机身
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&tier=high"})
            await c.drain(20)
            await c.js("window.__uni3d && window.__uni3d.setSurfaceTier('high')")
            for _ in range(6):
                st = await c.js("(()=>{try{return window.__uni3d.surface().mode}catch(e){return 'x'}})()")
                if st == "ground":
                    break
                await c.js("(()=>{try{return window.__uni3d.enterSurface()}catch(e){return String(e)}})()")
                await c.drain(6)
            air = await c.js("(()=>{try{return window.__uni3d.air()}catch(e){return String(e)}})()")
            if not (air and air.get("on")):
                await c.js("(()=>{try{return window.__uni3d.fly(true)}catch(e){return String(e)}})()")
            await c.drain(8)
            print("state:", await c.js("(()=>{try{const s=window.__uni3d.surface();return JSON.stringify({mode:s.mode,driving:s.driving,camMode:s.camMode});}catch(e){return String(e)}})()"))
            print("air:", await c.js("(()=>{try{return JSON.stringify(window.__uni3d.air());}catch(e){return String(e)}})()"))
            await shot("fly-hud")
            await c.js("(()=>{for(const s of ['.hud','.hudctl','header.topbar','#hudNav','#sceneDrawer','#spiritPanel','#routePanel','#surfHud','.surfveil'])"
                       "document.querySelectorAll(s).forEach(e=>e.style.display='none');return 'ok'})()")
            await c.drain(1.5)
            await shot("fly-clean")
            # 引擎满推（看尾焰）
            await c.js("(()=>{try{return window.__uni3d.setAir({thr:1});}catch(e){return String(e)}})()")
            await c.drain(2.0)
            await shot("fly-thrust")
            print("air2:", await c.js("(()=>{try{return JSON.stringify(window.__uni3d.air());}catch(e){return String(e)}})()"))
            # 滚转 70°：追尾机位只能看机背，滚起来才能读到机腹抗热瓦、蒙皮分块缝与翼前缘
            await c.js("(()=>{try{return window.__uni3d.setAir({roll:1.2, pitch:0.12, thr:0.8});}catch(e){return String(e)}})()")
            await c.drain(0.9)
            await shot("fly-bank")
            print("exceptions:", c.events[:5])

            # ---- 轨道档：星系航线面板 ----
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high"})
            await c.drain(18)
            print("orbit:", await c.js("(()=>{try{const u=window.__uni3d;return JSON.stringify({frames:u.frames(),targets:u.targets().length});}catch(e){return String(e)}})()"))
            await shot("orbit")
            await c.js("(()=>{try{document.getElementById('btnRoute').click();return 'ok'}catch(e){return String(e)}})()")
            await c.drain(1.6)
            await shot("orbit-route")
            print("route rows:", await c.js("(()=>{try{return document.querySelectorAll('#routeList .rrow').length}catch(e){return String(e)}})()"))
            print("route now:", await c.js("(()=>{try{return document.getElementById('routeNow').textContent}catch(e){return String(e)}})()"))
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
