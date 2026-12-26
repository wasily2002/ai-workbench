"""R137：地表起飞 → 近地轨道 → 航线选星 → 曲速抵达 → 落到另一颗星球。

验的是用户最早点名、但一直没端到端跑过的那条链：
  1. 在地表按 Y 起飞（R124 的加力爬升 / 穿云 / 卡门线 / 近地轨道四段）
  2. 切到轨道档后读到目标列表（R127 航线面板的数据源）
  3. 锁定一颗**别的**星球 → 曲速跃迁（R129/R130）
  4. 抵达后从轨道落到那颗星球的地表（这一步才是"访问"，此前从未验过）

用法：
  & .venv\\Scripts\\python.exe scripts\\r137_launch.py --port 9900 --gpu
产出：
  D:\\wbshots\\r137-launch.png  （爬升途中，天空已转暗）
  D:\\wbshots\\r137-warp.png   （曲速场里）
  D:\\wbshots\\r137-arrive.png （抵达环绕，目标星与船同框）
  D:\\wbshots\\r137-land.png   （另一颗星球的地表）

已知陷阱（历史）：
- headless SwiftShader 进 ground 后 1~3 s 必断 CDP，必须 --gpu；
- Page.captureScreenshot 对 WebGL 有几帧滞后，所以每张前先 drain 一会儿；
- 起飞这 6 秒是 setInterval 状态机，与帧率解耦，别用 rAF 假设判断进度。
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


SURF = ("(()=>{try{const s=window.__uni3d.surface();"
        "return JSON.stringify({mode:s.mode,active:!!s.active,alt:Math.round(s.alt||0),"
        "px:Math.round(s.px||0),pz:Math.round(s.pz||0),pt:s.planetTier,b:(s.buildings||[]).length})}"
        "catch(e){return 'ERR:'+e.message}})()")

NT = "(()=>{try{return (window.__uni3d.targets()||[]).length}catch(e){return -1}})()"

ENTER_SURF = """(()=>{try{
  const u=window.__uni3d, s=u.surface();
  if(s.active) return 'already';
  const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
  if(!ts.length) return 'no-world';
  const t=ts[0]; u.enterSurface(t); return 'enter:'+t.name;
}catch(e){return String(e)}})()"""

PRESS_Y = """(()=>{try{
  const mk=()=>new KeyboardEvent('keydown',{code:'KeyY',key:'y',bubbles:true});
  window.dispatchEvent(mk()); document.dispatchEvent(mk());
  return 'sent';
}catch(e){return String(e)}})()"""

# 太空档选一颗「不是当前这颗」的岩石行星，留引用给后面 lock / enterSurface。
# R137/R139 各踩一次的坑：按 ship 到目标的距离猜"哪颗是自己脚下这颗"不可靠
# （船起始位置离自己星球中心 410 单位，而 r 只有 21），两次都白跃迁回了我的星球。
# 现在直接用页面给的 planetInfo().id 比对；并优先挑 desert（= 火星）以便同时验建筑分档。
PICK = """(()=>{try{
  const u=window.__uni3d, a=u.targets()||[], sh=u.ship;
  const pi=(u.planetInfo?u.planetInfo():{})||{};
  const ws=a.filter(t=>t.kind==='world'&&t.planetKind!=='gas'&&t.id!==pi.id);
  const pref=ws.filter(t=>t.planetKind==='desert');
  const pick=pref.length?pref:ws;
  window.__r137ts=pick;
  return JSON.stringify({here:pi, all:ws.length+1, far:ws.length, desert:pref.length,
    list:pick.slice(0,5).map(t=>({id:t.id,name:t.name,kind:t.planetKind,km:t.radiusKm,
      d:Math.round(Math.hypot(sh.x-t.x,sh.z-t.z))}))});
}catch(e){return 'ERR:'+e.message}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9900)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    ap.add_argument("--tier", default="high")
    ap.add_argument("--smart", action="store_true", help="抢一个近期最省电的靶星（默认第一颗岩石行星）")
    ap.add_argument("--no-gpu", action="store_true")
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    if args.no_gpu:
        glflags = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    else:
        glflags = ["--use-gl=angle", "--use-angle=d3d11", "--enable-gpu-rasterization", "--ignore-gpu-blocklist"]
    proc = subprocess.Popen([CHROME, "--headless=new"] + glflags +
                            ["--hide-scrollbars",
                             "--disable-dev-shm-usage", "--renderer-process-limit=1",
                             "--js-flags=--max-old-space-size=512",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r137-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def snap(c, name):
        """Page.captureScreenshot 对 WebGL 有几帧滞后 —— 截前先多 drain 一会儿。"""
        r = await c.send("Page.captureScreenshot", {"format": "png"})
        b = r.get("result", {}).get("data")
        if not b:
            print(f"[{name}] 截屏失败")
            return None
        p = OUTDIR / f"r137-{name}.png"
        p.write_bytes(base64.b64decode(b))
        print(f"[{name}] -> {p}")
        return p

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
        async with websockets.connect(ws_url, max_size=None,
                                      ping_interval=None, ping_timeout=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")

            n = 0
            for attempt in range(3):
                await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=" + args.tier + "&land=1"})
                await c.drain(18)
                for _ in range(35):
                    n = await c.js(NT)
                    if isinstance(n, int) and n > 0:
                        break
                    await c.drain(2.0)
                print(f"targets(attempt {attempt + 1}):", n)
                if isinstance(n, int) and n > 0:
                    break
            if not isinstance(n, int) or n <= 0:
                raise SystemExit("轨道没建起来，换端口重跑")

            # 进地表（land=1 会自动下潜，但 descent 过场期间 enterSurface 会被忽略）
            for i in range(26):
                s = str(await c.js(SURF))
                if "ground" in s:
                    break
                if "descent" in s:
                    await c.drain(3.5)
                    continue
                print("enter:", await c.js(ENTER_SURF))
                await c.drain(3.5)
            s0 = str(await c.js(SURF))
            print("surf(ground):", s0)
            if "ground" not in s0:
                raise SystemExit(f"没进地表档：{s0}")
            await c.drain(2.5)
            print("home:", s0)

            # ---- 1) 起飞：地表 → 近地轨道 ----
            print("pressY:", await c.js(PRESS_Y))
            await c.drain(2.6)
            await snap(c, "launch")          # 加力爬升 / 穿云段
            left = False
            for _ in range(14):
                s = str(await c.js(SURF))
                print("surf(launch):", s)
                if "ground" not in s:
                    left = True
                    break
                await c.drain(1.6)
            if not left:
                print("!! 6 s 后仍在地表档 —— 起飞没触发")
            await c.drain(2.0)

            # ---- 2) 轨道档里选一颗别的星球 ----
            for _ in range(20):
                if (await c.js(NT) or 0) > 0:
                    break
                await c.drain(1.5)
            print("pick:", await c.js(PICK))
            lock = ("(()=>{try{const t=(window.__r137ts||[])[0];if(!t)return 'no-target';"
                    "window.__uni3d.lock(t.id);return 'locked:'+t.name+' km='+t.radiusKm}"
                    "catch(e){return 'ERR:'+e.message}})()")
            print("lock:", await c.js(lock))
            await c.drain(1.0)

            # ---- 3) 曲速 ----
            print("warp:", await c.js("(()=>{try{window.__uni3d.warp();return 'ok'}catch(e){return 'ERR:'+e.message}})()"))
            await c.drain(0.9)
            await snap(c, "warp")
            await c.drain(2.4)
            await snap(c, "arrive")
            print("arriveBanner:", await c.js(
                "(()=>{const b=document.getElementById('arriveBanner');"
                "return b?JSON.stringify({cls:b.className,name:(document.getElementById('arriveName')||{}).textContent,"
                "sub:(document.getElementById('arriveSub')||{}).textContent}):'no-banner'})()"))
            await c.drain(1.5)

            # ---- 4) 从轨道落到那颗星球的地表（"访问"这一步） ----
            enter = ("(()=>{try{const t=(window.__r137ts||[])[0];if(!t)return 'no-target';"
                     "window.__uni3d.enterSurface(t);return 'enter:'+t.name}"
                     "catch(e){return 'ERR:'+e.message}})()")
            print("enter:", await c.js(enter))
            landed = False
            for _ in range(30):
                s = str(await c.js(SURF))
                print("surf(land):", s)
                if "ground" in s:
                    landed = True
                    break
                await c.drain(2.0)
            await c.drain(3.0)
            await snap(c, "land")
            print("final:", await c.js(SURF))
            print("exceptions:", c.events[:6])
            print("RESULT", "LANDED" if landed else "NO-LAND")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
