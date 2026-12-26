"""R138：曲速层观感定价（深空 vs 白幕）定帧取证。

R137 的实测截图（r137-warp.png）里整屏被白光洗成白纸：星线宽 0.32°、alpha .88、
wave 峰值 .95，再叠 hot 的 .92 白 —— 三层加起来把深空底完全盖掉。
这一轮把线做细、alpha 压低、热核收到 30vmax/.30，然后在这个脚本里按三个播放头定帧对比：

  t=0.35 起航（星线刚展开）
  t=0.85 峰值（原白幕最狠的一帧，主要看这里）
  t=1.30 收尾（星线外扩、热核已散）

用例：& .venv\\Scripts\\python.exe scripts\\r138_warp.py --port 9930
产出：D:\\wbshots\\r138-warp-{a,b,c}.png

注意：__warpPose 直接写内联 transform/opacity，不依赖合成器推进动画
（headless 下 animation 不会自己跑，负 delay 还会被算成 100% 帧）。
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


NT = "(()=>{try{return (window.__uni3d.targets()||[]).length}catch(e){return -1}})()"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9930)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    ap.add_argument("--tier", default="high")
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new",
                             "--use-gl=angle", "--use-angle=d3d11",
                             "--enable-gpu-rasterization", "--ignore-gpu-blocklist",
                             "--hide-scrollbars",
                             "--disable-dev-shm-usage", "--renderer-process-limit=1",
                             "--js-flags=--max-old-space-size=512",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r138-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def snap(c, name):
        r = await c.send("Page.captureScreenshot", {"format": "png"})
        b = r.get("result", {}).get("data")
        if not b:
            print(f"[{name}] 截屏失败")
            return None
        p = OUTDIR / f"r138-warp-{name}.png"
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
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=" + args.tier})
            n = 0
            for _ in range(45):
                await c.drain(2.0)
                n = await c.js(NT)
                if isinstance(n, int) and n > 0:
                    break
            print("targets:", n)
            if not isinstance(n, int) or n <= 0:
                raise SystemExit("轨道没建起来，换端口重跑")
            await c.drain(2.0)

            for name, t in (("a", 0.35), ("b", 0.85), ("c", 1.30)):
                r = await c.js(f"(()=>{{try{{return window.__warpPose({t})}}catch(e){{return 'ERR:'+e.message}}}})()")
                print(f"pose {t}:", str(r)[:120])
                await c.drain(0.7)
                await snap(c, name)
            # 收尾：撤销曲速层，别把 on 状态留在页面上
            await c.js("(()=>{const e=document.getElementById('warpFx');"
                       "if(e){e.classList.remove('on');}"
                       "document.body.classList.remove('warping');return 'off'})()")
            print("exceptions:", c.events[:6])
            print("RESULT DONE")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
