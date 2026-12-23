"""顶点色体检：地形级大网格的顶点色均值 / 材质基色 / 贴图，判断"米白地面"是谁给的。"""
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
  let target = null;
  s.traverse(o => {
    if (target) return;
    if (!o.isMesh || o.type !== 'Mesh') return;
    const g = o.geometry;
    if (!g || !g.attributes || !g.attributes.position) return;
    if (g.attributes.position.count === 8160) target = o;
  });
  if (!target) return JSON.stringify({err: 'no near terrain'});
  const g = target.geometry, p = g.attributes.position, c = g.attributes.color;
  const buckets = {left: [0,0,0,0], right: [0,0,0,0], all: [0,0,0,0]};
  let bright = 0;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    const r = c.getX(i), gg = c.getY(i), b = c.getZ(i);
    buckets.all[0] += r; buckets.all[1] += gg; buckets.all[2] += b; buckets.all[3]++;
    if (r > 0.75 && gg > 0.75 && b > 0.7) bright++;
    if (Math.abs(y - 9) < 1.2 && z > 40 && z < 140 && Math.abs(x) < 120) {
      const k = x < 0 ? 'left' : 'right';
      buckets[k][0] += r; buckets[k][1] += gg; buckets[k][2] += b; buckets[k][3]++;
    }
  }
  const fmt = (b) => b[3] ? [+(b[0]/b[3]).toFixed(3), +(b[1]/b[3]).toFixed(3), +(b[2]/b[3]).toFixed(3), b[3]] : null;
  const m = target.material;
  return JSON.stringify({
    all: fmt(buckets.all), left: fmt(buckets.left), right: fmt(buckets.right),
    brightFrac: +(bright / p.count).toFixed(3),
    matColor: m.color.getHexString(), vcol: !!m.vertexColors, map: !!m.map,
    ready: !!(m.map && m.map.userData && m.map.userData.ready),
    hasColorAttr: !!c, matArray: Array.isArray(target.material),
    childCount: s.children.length,
  });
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9491
    chain = sys.argv[2] if len(sys.argv) > 2 else "street"
    paths = {"cockpit": "?drive=1&land=1&cam=1&pause=1", "street": "?drive=1&land=1&pause=1",
             "fly": "?fly=1&land=1&pause=1"}
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-v-{int(time.time())}",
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
