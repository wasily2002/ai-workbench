"""eval + 截图：隐藏/染色某类对象后立即抓图，用于"这块像素到底是谁画的"定位。

用法: python scripts/r96_hide.py <port> <expr-file> <out.png>
expr-file 里放一段 JS 表达式（返回字符串即可）。
"""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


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


async def main():
    port = int(sys.argv[1])
    expr = Path(sys.argv[2]).read_text(encoding="utf-8")
    out = sys.argv[3] if len(sys.argv) > 3 else r"D:\tmp-wb\hide.png"
    chain = sys.argv[4] if len(sys.argv) > 4 else "street"
    paths = {"cockpit": "?drive=1&land=1&cam=1&pause=1", "street": "?drive=1&land=1&pause=1",
             "fly": "?fly=1&land=1&pause=1"}
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-h-{int(time.time())}",
                             "--window-size=1600,900", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
            await c.send("Runtime.evaluate", {"expression": f"localStorage.setItem('wb_token',{json.dumps(tok)});'ok'", "returnByValue": True})
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html" + paths.get(chain, paths["street"])})
            await c.drain(26)
            r = await c.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
            val = r.get("result", {}).get("result", {})
            print("eval:", json.dumps(val, ensure_ascii=False)[:8000])
            await c.drain(2.5)
            shot = await c.send("Page.captureScreenshot", {"format": "png"})
            b64 = shot.get("result", {}).get("data") or ""
            if b64:
                Path(out).write_bytes(base64.b64decode(b64))
                print("saved:", out)
            else:
                print("no shot:", json.dumps(shot)[:300])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
