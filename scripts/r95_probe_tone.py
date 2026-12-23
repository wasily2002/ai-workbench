"""一次性诊断：去白闸是否执行、PBRKit 是否就绪、场景里到底哪些材质是亮的。"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
import urllib.request

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

PROBE = r"""(() => {
  const out = { toneDown: window.__toneDown || null, kinds: {}, bright: [] };
  const s = window.__uni3d.surfScene();
  s.traverse(o => {
    if (!(o.isMesh || o.isInstancedMesh)) return;
    const m = o.material;
    if (!m || Array.isArray(m)) return;
    const key = m.type + (m.map ? '+map' : '') + (o.isInstancedMesh ? '+inst' : '');
    out.kinds[key] = (out.kinds[key] || 0) + 1;
    if (m.color) {
      const c = m.color;
      const lum = 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;
      if (lum > 0.8) {
        let ic = 0;
        if (o.isInstancedMesh && o.instanceColor) {
          const a = o.instanceColor.array;
          let s2 = 0, n2 = 0;
          for (let i = 0; i < Math.min(a.length, 300); i += 3) { s2 += a[i]; n2++; }
          ic = +(s2 / Math.max(n2, 1)).toFixed(2);
        }
        out.bright.push({ t: m.type, map: !!m.map, lum: +lum.toFixed(2),
                          inst: o.isInstancedMesh ? o.count : 1, instColR: ic,
                          y: Math.round(o.position.y), geo: o.geometry && o.geometry.type });
      }
    }
  });
  out.bright = out.bright.slice(0, 10);
  return JSON.stringify(out);
})()"""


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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9441
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-w-{int(time.time())}",
                             "--window-size=1280,720", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&pause=1"})
            await c.drain(26)
            r = await c.send("Runtime.evaluate", {"expression": PROBE, "returnByValue": True})
            val = r.get("result", {}).get("result", {}).get("value")
            print(json.dumps(json.loads(val) if val else r, ensure_ascii=False, indent=1))
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
