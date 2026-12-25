"""R129：曲速航行过程取证（星流速度线 + 位置在中点切换）。

验四件事：
1. 跃迁不再"点了就到"：位置在曲速场最亮那一帧（p=0.5）才切
2. 星流速度线真的画出来了（canvas 2D 覆盖层，不受 SwiftShader 帧滞后影响，截图可信）
3. 能量照扣 25、warping 锁会自己放开
4. 抵达后航线面板/锁定状态与实际位置一致

用法：python scripts\\r129_warp.py --port 9510
产出：D:\\wbshots\\r129-warp-a.png（加速段）、r129-warp-b.png（中点）、r129-warp-c.png（减速段）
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


SHIP = """(()=>{try{const s=window.__uni3d.ship;
  return JSON.stringify({x:+s.x.toFixed(1),z:+s.z.toFixed(1),e:+s.energy.toFixed(1),warping:!!s.warping})}catch(e){return String(e)}})()"""

PICK = """(()=>{try{const u=window.__uni3d;const ts=(u.targets()||[]).filter(t=>t.kind==='world');
  const me=u.ship;ts.sort((a,b)=>Math.hypot(a.x-me.x,a.z-me.z)-Math.hypot(b.x-me.x,b.z-me.z));
  const t=ts[Math.min(2,ts.length-1)];u.lock(t.id);
  return JSON.stringify({id:t.id,name:t.name,x:+t.x.toFixed(0),z:+t.z.toFixed(0),
    d:+Math.hypot(t.x-me.x,t.z-me.z).toFixed(0)})}catch(e){return String(e)}})()"""

FX = """(()=>{const el=document.getElementById('warpFx');
  if(!el) return 'no-el';
  const w=el.querySelector('.wave'), c=el.querySelector('.core');
  const cw=w?getComputedStyle(w):null;
  return JSON.stringify({on:el.classList.contains('on'),disp:getComputedStyle(el).display,
    wOp:cw?cw.opacity:null,wTr:cw?cw.transform:null,
    coreOp:c?getComputedStyle(c).opacity:null})})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9510)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r129-' + str(int(time.time())))}",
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
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high"})
            await c.drain(20)

            async def shot(name):
                p = OUTDIR / f"r129-warp-{name}.png"
                r = await c.send("Page.captureScreenshot", {"format": "png"})
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            print("pick:", await c.js(PICK))
            print("before:", await c.js(SHIP))
            # ---- 1) 产品路径：真实跃迁（1.7 s），验位置在曲速中点切换 ----
            await c.js("(()=>{try{window.__uni3d.warp();return 'go'}catch(e){return String(e)}})()")
            await c.drain(0.28)
            print("fx-a:", await c.js(FX))
            print("mid-a:", await c.js(SHIP))
            await c.drain(2.6)
            print("after:", await c.js(SHIP))

            # ---- 2) 曲速层定帧取证：headless 的合成器几乎不推进 CSS 动画，
            #         跑起来永远截到 0% 帧；只能把动画暂停并给负 delay 定帧。 ----
            for tag, ts in (("a", 0.55), ("b", 0.90), ("c", 1.35)):
                print(f"pose-{tag}:", await c.js(
                    f"(()=>{{try{{return window.__warpPose({ts})}}catch(e){{return String(e)}}}})()"))
                await c.drain(0.35)
                print(f"slow-{tag}:", await c.js(FX))
                await shot(tag)
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
