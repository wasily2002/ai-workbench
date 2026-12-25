"""R127b：天空过渡（uSpace 三档）+ 轨道船近景 + 抵达镜头。

用法：python scripts\\r127b_sky.py --port 9421
产出：D:\\wbshots\\r127b-sky{0,50,90}.png、r127b-orbit-close.png、r127b-orbit-arrive.png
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


SKY_SET = """(()=>{try{
  const s=window.__uni3d.surfScene(); let n=0; const k=%f;
  s.traverse(o=>{const u=o.material&&o.material.uniforms;
    if(u&&u.uSpace){u.uSpace.value=k; if(u.uCloudOn) u.uCloudOn.value=%f; n++;}});
  // 真实流程里 launch 会把雾色一起压暗；探针手改 uSpace 时必须同步，
  // 否则截出来的是"天黑了但雾还亮"的假象（第一版取证就踩了这个坑）。
  if(s.fog&&s.fog.color) s.fog.color.setRGB(0.812*(1-k)+0.008*k, 0.890*(1-k)+0.012*k, 0.960*(1-k)+0.024*k);
  return n;}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9421)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r127b-' + str(int(time.time())))}",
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
                p = OUTDIR / f"r127b-{name}.png"
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&tier=high"})
            await c.drain(20)
            await c.js("window.__uni3d && window.__uni3d.setSurfaceTier('high')")
            for _ in range(6):
                st = await c.js("(()=>{try{return window.__uni3d.surface().mode}catch(e){return 'x'}})()")
                if st == "ground":
                    break
                await c.js("(()=>{try{return window.__uni3d.enterSurface()}catch(e){return String(e)}})()")
                await c.drain(6)
            if not (await c.js("(()=>{try{return window.__uni3d.air().on}catch(e){return false}})()")):
                await c.js("(()=>{try{return window.__uni3d.fly(true)}catch(e){return String(e)}})()")
            await c.drain(9)
            # HUD 遮掉，只看天
            await c.js("(()=>{for(const s of ['.hud','.hudctl','header.topbar','#sceneDrawer','#spiritPanel','#routePanel','#surfHud','.surfveil','#surfHint','.actionbar'])"
                       "document.querySelectorAll(s).forEach(e=>e.style.display='none');return 'ok'})()")
            await c.drain(1.0)
            await shot("sky0")
            print("sky set 0.5:", await c.js(SKY_SET % (0.5, 0.45)))
            await c.drain(1.4)
            await shot("sky50")
            print("sky set 0.92:", await c.js(SKY_SET % (0.92, 0.0)))
            await c.drain(1.4)
            await shot("sky90")

            # ---- 轨道档：船近景 + 抵达镜头 ----
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high"})
            await c.drain(20)
            print("orbit:", await c.js("(()=>{try{const u=window.__uni3d;return JSON.stringify({frames:u.frames(),len:u.shipLen()})}catch(e){return String(e)}})()"))
            # 轨道档追尾机位被主循环重写、cam.dist 收了也只有百来像素，
            # 直接锁 camera 摆一个近景（__wbCamLock 在轨道档有效）。
            print("orbit-close cam:", await c.js(
                "(()=>{try{const u=window.__uni3d,C=u.camera,g=u.shipGroup(),L=u.shipLen(),p=g.position,a=L*1.05;"
                "C.position.set(p.x+a*0.86,p.y+a*0.40,p.z+a*0.86);C.lookAt(p.x,p.y,p.z);"
                "window.__wbCamLock=true;return JSON.stringify({L:L,py:p.y});}catch(e){return String(e)}})()"))
            await c.drain(2.5)
            await shot("orbit-close")
            await c.js("(()=>{window.__wbCamLock=false;return 'ok'})()")
            print("lock+warp:", await c.js(
                "(()=>{try{const u=window.__uni3d;const t=u.targets().find(x=>x.kind==='world');"
                "if(!t) return 'no-world';u.lock(t.id);u.warp();return t.name;}catch(e){return String(e)}})()"))
            await c.drain(1.3)
            await shot("orbit-arrive")
            print("exceptions:", c.events[:5])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
