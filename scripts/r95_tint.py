"""红色实验：把 raycast 命中的那个「白块」染红并截图，确认屏幕上的白块到底是谁。"""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import time
import urllib.request

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

TINT = r"""(() => {
  const u = window.__uni3d, three = u.THREE;
  const s = u.surfScene(), cam = u.surfCamObj();
  const rc = new three.Raycaster();
  const W = csW, H = csH;
  const pts = POINTS;
  const out = [];
  const done = new Set();
  for (const [px, py] of pts) {
    const ndc = new three.Vector2((px / W) * 2 - 1, -((py / H) * 2 - 1));
    rc.setFromCamera(ndc, cam);
    const hits = rc.intersectObjects(s.children, true);
    if (!hits.length) { out.push({ px, py, miss: true }); continue; }
    const o = hits[0].object;
    if (done.has(o.material)) { out.push({ px, py, dup: true }); continue; }
    done.add(o.material);
    const m = o.material;
    if (m.color) m.color.setHex(0xff0000);
    if (m.map) m.map = null;
    if (m.emissive) m.emissive.setHex(0x000000);
    m.needsUpdate = true;
    let p = o, chain = [];
    for (let i = 0; i < 5 && p; i++) { chain.push((p.type || '?') + (p.name ? '#' + p.name : '')); p = p.parent; }
    out.push({ px, py, d: Math.round(hits[0].distance),
               at: [Math.round(hits[0].point.x), Math.round(hits[0].point.y), Math.round(hits[0].point.z)],
               geo: o.geometry && o.geometry.type, mat: m.type,
               inst: o.isInstancedMesh ? o.count : 1, chain: chain.join('<') });
  }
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9451
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-t-{int(time.time())}",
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
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&pause=1"})
            await c.drain(28)
            cs = await c.send("Runtime.evaluate", {"expression": "JSON.stringify([innerWidth, innerHeight])", "returnByValue": True})
            cw, ch = json.loads(cs["result"]["result"]["value"])
            expr = (TINT.replace("csW", str(cw)).replace("csH", str(ch))
                        .replace("POINTS", json.dumps([[270, 430], [400, 380], [660, 395], [1160, 420]])))
            r = await c.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            print("TINT", json.dumps(r.get("result", {}).get("result", {}).get("value"), ensure_ascii=False))
            await c.drain(2.5)
            shot = await c.send("Page.captureScreenshot", {"format": "png"})
            data = shot.get("result", {}).get("data")
            if data:
                open(r"D:\tmp-wb\shot-tint.png", "wb").write(base64.b64decode(data))
                print("saved D:\\tmp-wb\\shot-tint.png")
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
