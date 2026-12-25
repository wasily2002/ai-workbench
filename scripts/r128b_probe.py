"""R128b 诊断：spWatch 写进去的 yaw 为什么读回 0/NaN。"""
from __future__ import annotations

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
PORT = 9448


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
        res = r.get("result", {})
        if res.get("exceptionDetails"):
            return "EXC: " + str(res["exceptionDetails"].get("exception", {}).get("description"))
        return res.get("result", {}).get("value")


async def main():
    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={PORT}",
                             f"--user-data-dir={OUTDIR / ('cdp-probe-' + str(int(time.time())))}",
                             "--window-size=1280,800", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(80):
            try:
                for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2)):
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
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high&land=1"})
            await c.drain(22)
            print("enter:", await c.js("""(()=>{const u=window.__uni3d;
              const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
              u.enterSurface(ts[0]); return ts[0].name})()"""))
            for _ in range(8):
                s = await c.js("(()=>{const s=window.__uni3d.surface();return s.mode})()")
                if s == "ground":
                    break
                await c.drain(3.0)
            print("mode:", await c.js("window.__uni3d.surface().mode"))

            # 同一性：用 __uni3d.view 写 yaw=0.5，看读回
            print("view:", await c.js("(()=>{const u=window.__uni3d;u.view(null,0.5);return u.surface().yaw})()"))
            print("watch set:", await c.js("JSON.stringify(window.__wbSpirit.watch(-52,-46))"))
            print("goto:", await c.js("window.__wbSpirit.gotoWatch()"))
            print("after:", await c.js("""(()=>{const s=window.__uni3d.surface();
              return JSON.stringify({yaw:s.yaw, yawS:String(s.yaw), px:s.px, pz:s.pz, py:s.py,
                lookYaw:s.lookYaw, eye:s.eye})})()"""))
            await c.drain(1.0)
            print("later:", await c.js("(()=>{const s=window.__uni3d.surface();return JSON.stringify({yaw:s.yaw,px:s.px,pz:s.pz})})()"))
            print("exceptions:", c.events[:5])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
