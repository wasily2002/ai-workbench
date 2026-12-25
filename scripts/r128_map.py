"""R128：星系图取证 —— 面板能否画出来、点一颗能不能锁定。

用法：python scripts\\r128_map.py --port 9441
产出：D:\\wbshots\\r128-maplist.png（面板整屏）、r128-map-zoom.png（图 + 列表近景）、r128-map-locked.png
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


# 图上派发一次真实 click（走 canvas 的命中判定，不绕过 UI 直接 lock）
CLICK_HIT = """(()=>{try{
  const hits=window.__wbRouteHits(); if(!hits||!hits.length) return 'no-hits';
  const cv=document.getElementById('routeMap'); const r=cv.getBoundingClientRect();
  const h=hits[0];
  cv.dispatchEvent(new MouseEvent('click',{bubbles:true,
    clientX:r.left+h.x*(r.width/cv.width), clientY:r.top+h.y*(r.height/cv.height)}));
  return h.t.name;
}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9441)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r128-' + str(int(time.time())))}",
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

            async def shot(name, clip=None):
                p = OUTDIR / f"r128-{name}.png"
                params = {"format": "png"}
                if clip:
                    params["clip"] = dict(clip, scale=2)
                r = await c.send("Page.captureScreenshot", params)
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high"})
            await c.drain(20)
            await c.js("(()=>{try{const b=document.getElementById('btnRoute');b.click();return 'ok'}catch(e){return String(e)}})()")
            await c.drain(2.0)
            print("hits:", await c.js(
                "(()=>{try{const h=window.__wbRouteHits()||[];return JSON.stringify({n:h.length,"
                "names:h.slice(0,4).map(x=>x.t.name)})}catch(e){return String(e)}})()"))
            # 整屏（看抽屉 + HUD 让位）
            await shot("maplist")
            # 面板近景：右 348px 全高
            await shot("map-zoom", {"x": args.w - 348, "y": 0, "width": 348, "height": args.h})
            print("click:", await c.js(CLICK_HIT))
            await c.drain(1.2)
            print("now:", await c.js("(()=>{try{return document.getElementById('routeNow').textContent}catch(e){return String(e)}})()"))
            await shot("map-locked", {"x": args.w - 348, "y": 0, "width": 348, "height": args.h})
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
