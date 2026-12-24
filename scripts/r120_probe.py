"""R120 诊断：把玩家车每个子件的世界 AABB + 材质色打出来，定位车尾那块白条是谁。

用法：python scripts\\r120_probe.py --port 10401
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\tmp-wb")

SETUP = """(()=>{
  const v = window.__wbView, R = window.__wbRenderer;
  if (!v || !R) return 'no view';
  const m = v.surface.carMesh;
  if (!m) return 'no carMesh';
  R.setAnimationLoop(null);
  window.requestAnimationFrame = () => 0;
  v.scene.attach(m);
  m.position.set(0, 0.02, 0);
  m.rotation.set(0, 0, 0);
  m.updateMatrixWorld(true);
  return 'ok';
})()"""

DUMP = """(()=>{
  const v = window.__wbView, m = v.surface.carMesh;
  const out = [];
  m.updateMatrixWorld(true);
  m.traverse(o => {
    if (!o.isMesh || !o.geometry) return;
    const g = o.geometry; g.computeBoundingBox();
    const bb = g.boundingBox.clone().applyMatrix4(o.matrixWorld);
    const mat = Array.isArray(o.material) ? o.material[0] : o.material;
    out.push({
      t: g.type, n: g.attributes.position.count,
      mat: mat ? '#' + mat.color.getHexString() : '-',
      side: mat ? mat.side : -1,
      min: [bb.min.x, bb.min.y, bb.min.z].map(n => +n.toFixed(3)),
      max: [bb.max.x, bb.max.y, bb.max.z].map(n => +n.toFixed(3)),
      vis: o.visible,
    });
  });
  return JSON.stringify(out);
})()"""


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=10401)
    ap.add_argument("--tier", default="high")
    ap.add_argument("--w", type=int, default=960)
    ap.add_argument("--h", type=int, default=540)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r120p-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        async with websockets.connect(ws_url, max_size=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable"):
                await c.send(m)
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'", "returnByValue": True})
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?drive=1&land=1&pause=1&noauto=1&tier=" + args.tier})
            await c.drain(28)
            s = await c.send("Runtime.evaluate", {"expression": SETUP, "returnByValue": True})
            print("setup:", s.get("result", {}).get("result", {}).get("value"))
            d = await c.send("Runtime.evaluate", {"expression": DUMP, "returnByValue": True})
            raw = d.get("result", {}).get("result", {}).get("value")
            rows = json.loads(raw) if raw else []
            print(f"parts: {len(rows)}")
            for r in rows:
                flag = "TAIL" if r["max"][2] > 1.85 else "    "
                print(f'{flag} {r["t"]:<20} n={r["n"]:<6} mat={r["mat"]} side={r["side"]} '
                      f'x[{r["min"][0]:>6},{r["max"][0]:>6}] y[{r["min"][1]:>6},{r["max"][1]:>6}] '
                      f'z[{r["min"][2]:>6},{r["max"][2]:>6}] vis={r["vis"]}')
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
