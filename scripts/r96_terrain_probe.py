"""地形材质体检：近景极坐标地形与远景网格的 map/uv/顶点色是否真的生效。"""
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
  const rows = [];
  s.traverse(o => {
    if (!o.isMesh || o.type !== 'Mesh') return;
    const g = o.geometry;
    if (!g || !g.attributes || !g.attributes.position) return;
    const n = g.attributes.position.count;
    if (n < 1500) return;                     // 只看地形级的大网格
    const m = o.material;
    const map = m && m.map;
    rows.push({
      verts: n,
      uv: !!g.attributes.uv,
      uv0: g.attributes.uv ? [+g.attributes.uv.getX(1).toFixed(2), +g.attributes.uv.getY(1).toFixed(2)] : null,
      vcol: !!(m && m.vertexColors),
      mat: m && m.type,
      color: m && m.color ? m.color.getHexString() : '-',
      map: !!map,
      ready: !!(map && map.userData && map.userData.ready),
      rep: map ? [+map.repeat.x.toFixed(4), +map.repeat.y.toFixed(4)] : null,
      nm: !!(m && m.normalMap),
      rough: m && typeof m.roughness === 'number' ? +m.roughness.toFixed(2) : null,
    });
  });
  rows.sort((a, b) => b.verts - a.verts);
  return JSON.stringify(rows.slice(0, 8));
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9461
    chain = sys.argv[2] if len(sys.argv) > 2 else "cockpit"
    paths = {"cockpit": "?drive=1&land=1&cam=1&pause=1", "street": "?drive=1&land=1&pause=1",
             "fly": "?fly=1&land=1&pause=1"}
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-g-{int(time.time())}",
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

