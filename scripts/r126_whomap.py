"""R126：定位「俯视下一片纯白盒子」到底是谁。

做法（沿用 tint 思路，但不 raycast —— 本场景 raycast 会抛 null matrixWorld）：
遍历 scene，把「屏幕投影后落在画面下半部、且材质反照率偏亮/无贴图」的 mesh 全部列出来，
带几何类型、包围盒尺寸、位置、材质颜色与贴图有无。先认人，再改源头。
用法：python scripts/r126_whomap.py <cdp_port>
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = os.environ.get("WB_SHOT_DIR") or r"D:\wbshots"

PROBE = r"""
(() => {
  const V = window.__wbView; if (!V) return 'no-view';
  const THREE = window.__uni3d.THREE;
  const scene = V.scene;
  const groups = {};
  scene.traverse(o => {
    if (!o.isMesh || !o.material) return;
    const mat = Array.isArray(o.material) ? o.material[0] : o.material;
    const key = (o.isInstancedMesh ? 'INST:' : 'MESH:') + (o.geometry ? o.geometry.type : '?') +
                '#' + (mat.color ? mat.color.getHexString() : 'none') +
                '|map=' + (mat.map ? 'Y' : 'N') + '|' + mat.type;
    if (!groups[key]) groups[key] = { n: 0, inst: 0, img: null };
    groups[key].n++;
    groups[key].inst += o.isInstancedMesh ? o.count : 1;
    if (mat.map && mat.map.image) groups[key].img = mat.map.image.width + 'x' + mat.map.image.height;
  });
  const arr = Object.keys(groups).map(k => ({ k: k, mesh: groups[k].n, inst: groups[k].inst, img: groups[k].img }))
    .sort((a, b) => b.inst - a.inst).slice(0, 24);
  return JSON.stringify(arr, null, 1);
})()
"""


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

    async def shot(self, path):
        r = await self.send("Page.captureScreenshot", {"format": "png"})
        b64 = r.get("result", {}).get("data")
        if not b64:
            print("shot failed", r)
            return False
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        print("->", path)
        return True


async def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9981
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    prof = OUT + "\\cdp-wm-" + str(int(time.time()))
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                             "--window-size=1600,900", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
            await c.send("Runtime.evaluate", {
                "expression": f"localStorage.setItem('wb_token',{json.dumps(tok)});'ok'", "returnByValue": True})
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?drive=1&land=1&pause=1&tier=high"})
            await c.drain(30)
            r = await c.send("Runtime.evaluate", {"expression": PROBE, "returnByValue": True})
            print(r.get("result", {}).get("result", {}).get("value"))
            await c.shot(OUT + "\\r126-before.png")
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
