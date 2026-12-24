"""屏幕取样射线：从相机往若干屏幕点打射线，打印命中对象的类型/材质/尺寸/顶点数。"""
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
  const u = window.__uni3d;
  const s = u.surfScene();
  const cam = u.surfCamObj();
  const T = u.THREE;
  const rc = new T.Raycaster();
  const pts = [[0.921,0.425],[0.930,0.385]];
  const rows = [];
  for (const [px, py] of pts) {
    rc.setFromCamera(new T.Vector2(px * 2 - 1, -(py * 2 - 1)), cam);
    const hits = rc.intersectObjects(s.children, true);
    const h = hits[0];
    if (!h) { rows.push({px, py, miss: true}); continue; }
    const o = h.object, m = o.material, g = o.geometry;
    const bb = g && g.computeBoundingBox ? (g.boundingBox || (g.computeBoundingBox(), g.boundingBox)) : null;
    rows.push({px, py, d: +h.distance.toFixed(1), pt: [+h.point.x.toFixed(1), +h.point.y.toFixed(1), +h.point.z.toFixed(1)],
      otype: o.type, isMesh: !!o.isMesh, isSprite: !!o.isSprite, name: o.name || '-', parent: (o.parent && o.parent.name) || (o.parent && o.parent.type) || '-', group: (o.parent && o.parent.parent && o.parent.parent.name) || '-',
      verts: g && g.attributes && g.attributes.position ? g.attributes.position.count : 0,
      mat: m && m.type, col: m && m.color ? m.color.getHexString() : '-',
      map: !!(m && m.map), transparent: !!(m && m.transparent), opacity: m && typeof m.opacity === 'number' ? m.opacity : null,
      emissive: m && m.emissive ? m.emissive.getHexString() : '-',
      sizeXZ: bb ? [+(bb.max.x - bb.min.x).toFixed(0), +(bb.max.z - bb.min.z).toFixed(0)] : null,
      y: bb ? [+bb.min.y.toFixed(1), +bb.max.y.toFixed(1)] : null});
  }
  return JSON.stringify(rows);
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9495
    chain = sys.argv[2] if len(sys.argv) > 2 else "street"
    paths = {"cockpit": "?drive=1&land=1&cam=1&pause=1", "street": "?drive=1&land=1&pause=1",
             "fly": "?fly=1&land=1&pause=1"}
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-p-{int(time.time())}",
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
            await c.drain(28)
            r = await c.send("Runtime.evaluate", {"expression": PROBE, "returnByValue": True})
            val = r.get("result", {}).get("result", {}).get("value")
            print(json.dumps(json.loads(val) if val else r, ensure_ascii=False, indent=1))
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
