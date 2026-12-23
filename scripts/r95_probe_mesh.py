"""定位飞行档里那片「白积木」：列出场景所有 InstancedMesh / Mesh 的材质与包围盒。"""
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
OUT = Path(r"D:\tmp-wb")

PROBE = r"""(() => {
  const rows = [];
  const s = window.__uni3d.surfScene();
  if (!s) return JSON.stringify({ err: 'no scene' });
  s.traverse(o => {
    if (!o.isMesh && !o.isInstancedMesh) return;
    const m = o.material;
    if (!m || Array.isArray(m)) return;
    const c = m.color ? m.color.getHexString() : '-';
    const row = {
      type: o.type, count: o.count || 1, mat: m.type, color: c,
      map: !!m.map, pbr: (m.userData && m.userData.pbrName) || '',
      y: Math.round(o.position.y),
    };
    if (o.isInstancedMesh) {
      let minY = 1e9, maxY = -1e9, maxR = 0;
      const mtx = new THREE.Matrix4(), v = new THREE.Vector3();
      for (let i = 0; i < Math.min(o.count, 400); i++) {
        o.getMatrixAt(i, mtx);
        v.setFromMatrixPosition(mtx);
        minY = Math.min(minY, v.y); maxY = Math.max(maxY, v.y);
        maxR = Math.max(maxR, Math.hypot(v.x, v.z));
      }
      row.span = [Math.round(minY), Math.round(maxY), Math.round(maxR)];
    }
    rows.push(row);
  });
  // 只留下"分布在城市圆盘之外"的实例组：白积木就在那一圈
  const far = rows.filter(r => r.span && r.span[2] > 700);
  far.sort((a, b) => b.span[2] - a.span[2]);
  return JSON.stringify({ far: far.slice(0, 12), all: rows.length });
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9421
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-p-{int(time.time())}",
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
            print(json.dumps(json.loads(val) if val else {}, ensure_ascii=False, indent=1))
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
