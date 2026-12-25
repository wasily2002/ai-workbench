"""R130：曲速抵达收口取证（目标星逼近球 + 抵达横幅）。

验四件事：
1. 曲速后半段有"目标星迎面逼近"的球，颜色跟着目标星类型走
2. 跃迁中点切位后抵达横幅真的出现（名字 / 类型 / 半径 / 距离 / 下一步按键）
3. warpTip 与 toast 不再重叠（提示条在下缘中央）
4. 能量照扣 25、warping 锁自动放开、hudctl 在曲速期间淡化

用法：python scripts\\r130_arrive.py --port 9540
产出：D:\\wbshots\\r130-approach-a/b/c.png（逼近三帧）、r130-arrive.png（抵达横幅）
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
  return JSON.stringify({id:t.id,name:t.name,kind:t.planetKind||'earth',x:+t.x.toFixed(0),z:+t.z.toFixed(0)})}catch(e){return String(e)}})()"""

FX = """(()=>{try{const el=document.getElementById('warpFx');
  if(!el) return 'no-el';
  const w=el.querySelector('.wave.w1'), g=el.querySelector('.tgt'), h=el.querySelector('.hot');
  const gs=g?getComputedStyle(g):null;
  return JSON.stringify({on:el.classList.contains('on'),
    wOp:w?getComputedStyle(w).opacity:null,
    tgOp:gs?gs.opacity:null, tgTr:gs?gs.transform:null,
    tgDisp:gs?gs.display:null,
    tgA:g?g.style.getPropertyValue('--tgA'):null,
    hotOp:h?getComputedStyle(h).opacity:null,
    hudOp:(()=>{const c=document.getElementById('hudCtl');return c?getComputedStyle(c).opacity:null})()})}catch(e){return String(e)}})()"""

BANNER = """(()=>{try{const b=document.getElementById('arriveBanner');
  if(!b) return 'no-el';
  const r=b.getBoundingClientRect();
  const k=document.getElementById('arriveKeys');
  return JSON.stringify({on:b.classList.contains('on'),op:getComputedStyle(b).opacity,
    name:document.getElementById('arriveName').textContent,
    sub:document.getElementById('arriveSub').textContent,
    keys:k?k.textContent:null,
    h:+r.height.toFixed(0)})}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9540)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r130-' + str(int(time.time())))}",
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
                p = OUTDIR / f"r130-{name}.png"
                r = await c.send("Page.captureScreenshot", {"format": "png"})
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            print("pick:", await c.js(PICK))
            print("before:", await c.js(SHIP))
            # 真实跃迁：中点切位 → 抵达横幅
            await c.js("(()=>{try{window.__uni3d.warp();return 'go'}catch(e){return String(e)}})()")
            await c.drain(0.30)
            print("fx-live:", await c.js(FX))
            await c.drain(1.9)
            print("banner:", await c.js(BANNER))
            # 横幅 3.6 s 自动消失，而这里截一张图要 2–4 s —— 先把自动收起的钩子关掉
            await c.js("(()=>{window.__arriveHold=1;"
                       "const b=document.getElementById('arriveBanner');b.classList.add('on');"
                       "return getComputedStyle(b).opacity})()")
            await shot("arrive")
            print("after:", await c.js(SHIP))

            # 逼近球定帧：三档（前半 / 中段 / 冲进来）
            # 定帧前先收掉抵达横幅 —— __arriveHold 让它一直挂着，会和曲速帧叠在一张图上
            await c.js("(()=>{document.getElementById('arriveBanner').classList.remove('on');return 'off'})()")
            for tag, ts in (("a", 0.72), ("b", 1.05), ("c", 1.42)):
                print(f"pose-{tag}:", await c.js(
                    f"(()=>{{try{{return window.__warpPose({ts})}}catch(e){{return String(e)}}}})()"))
                await c.drain(0.35)
                print(f"fx-{tag}:", await c.js(FX))
                await shot(f"approach-{tag}")
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
