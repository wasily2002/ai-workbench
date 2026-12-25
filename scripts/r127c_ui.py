"""R127c：世界页外壳自检 —— 顶部是否还是"一大堆菜单"、菜单是否真收进页面内抽屉。

用法：python scripts\\r127c_ui.py --port 9432
产出：D:\\wbshots\\r127c-world.png、r127c-drawer.png、r127c-spirit.png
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


# 顶栏自检：把所有在视口顶部 120px 内、可见的按钮/链接列出来。
# 目标是"顶栏只剩标题 + 状态徽标"，功能入口在页面内抽屉里。
TOPBAR_PROBE = """(()=>{try{
  const out=[];
  const vw=innerWidth;
  document.querySelectorAll('button,a,[role=button]').forEach(e=>{
    const r=e.getBoundingClientRect();
    if(r.width<6||r.height<6) return;
    if(r.top>120||r.bottom<0) return;
    const st=getComputedStyle(e);
    if(st.display==='none'||st.visibility==='hidden'||st.opacity==='0') return;
    out.push({t:(e.textContent||'').trim().slice(0,10), x:Math.round(r.left), y:Math.round(r.top), w:Math.round(r.width)});
  });
  const dr=document.getElementById('sceneDrawer');
  return JSON.stringify({vw:vw, top:out, drawer: dr?getComputedStyle(dr).display:'none'});
}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9432)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r127c-' + str(int(time.time())))}",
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

            async def shot(name):
                r = await c.send("Page.captureScreenshot", {"format": "png"})
                p = OUTDIR / f"r127c-{name}.png"
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&tier=high"})
            await c.drain(20)
            await c.js("window.__uni3d && window.__uni3d.setSurfaceTier('high')")
            for _ in range(6):
                if (await c.js("(()=>{try{return window.__uni3d.surface().mode}catch(e){return 'x'}})()")) == "ground":
                    break
                await c.js("(()=>{try{return window.__uni3d.enterSurface()}catch(e){return String(e)}})()")
                await c.drain(6)
            await c.drain(6)
            print("topbar:", await c.js(TOPBAR_PROBE))
            await shot("world")

            print("drawer open:", await c.js(
                "(()=>{try{const b=document.getElementById('btnScene')||document.querySelector('[data-act=scene]');"
                "if(b){b.click();return 'clicked';}return 'no-btn'}catch(e){return String(e)}})()"))
            await c.drain(1.2)
            await shot("drawer")

            print("spirit:", await c.js(
                "(()=>{try{window.__wbSpirit.open();return 'ok'}catch(e){return String(e)}})()"))
            await c.drain(1.4)
            await shot("spirit")
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
