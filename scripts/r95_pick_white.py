"""在飞行档画面上对那几个「白积木」做 raycast，读出它到底是哪个函数建的。"""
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
  const out = [];
  const u = window.__uni3d;
  const s = u.surfScene(), cam = s.camera || u.surfScene().camera;
  const three = u.THREE;
  const cam2 = u.surfCamObj();
  const rc = new three.Raycaster();
  const pts = [[344,376],[170,420],[500,430],[620,400]];
  const c = window.__uni3d.surfScene();
  for (const [px, py] of pts) {
    const ndc = new three.Vector2((px / 1280) * 2 - 1, -((py / 720) * 2 - 1));
    rc.setFromCamera(ndc, cam2);
    const hits = rc.intersectObjects(c.children, true).slice(0, 3);
    for (const h of hits) {
      const o = h.object;
      const chain = [];
      let p = o;
      for (let i = 0; i < 4 && p; i++) { chain.push((p.type || '?') + (p.name ? '#' + p.name : '')); p = p.parent; }
      const m = o.material;
      out.push({
        px, py, d: Math.round(h.distance),
        at: [Math.round(h.point.x), Math.round(h.point.y), Math.round(h.point.z)],
        r: Math.round(Math.hypot(h.point.x, h.point.z)),
        chain: chain.join(' < '),
        geo: o.geometry && o.geometry.type,
        color: m && m.color ? m.color.getHexString() : '-',
        map: !!(m && m.map), mat: m && m.type,
        inst: o.isInstancedMesh ? o.count : 1,
      });
    }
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9431
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-q-{int(time.time())}",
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
            res = r.get("result", {})
            if res.get("exceptionDetails"):
                print("EXC", json.dumps(res["exceptionDetails"], ensure_ascii=False)[:800])
            val = res.get("result", {}).get("value")
            print(json.dumps(json.loads(val) if val else r, ensure_ascii=False, indent=1))
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
