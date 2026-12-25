"""R126：把「俯视下的纯白盒子」染红/绿/蓝，确认是谁。

沿用 r95_tint 的思路，但不用 raycast（本场景 raycast 会抛 matrixWorld null）：
直接按材质基色精确匹配 → 整批改色 → 同一机位截图对比。
机位用精灵结果帧那一组（俯视 38°），因为白盒子只在这个视角下明显。
用法：python scripts/r126_tint.py <cdp_port>
产品：r126-tint-A.png（原样）/ -B.png（#b4bac0 染红）/ -C.png（#9aa0a8 绿 + #6e747d 蓝）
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

CAM = r"""
(() => {
  const V = window.__wbView; if (!V) return 'no-view';
  if (!window.__wbShotAt) return 'no-shotat';
  // 直接用精灵结果帧的机位拍（spShotAt 内部自己建临时相机、自己处理天空穹顶）
  return window.__wbShotAt(-76, 20, -46, 88, 760) ? 'shot-ok' : 'shot-fail';
})()
"""

DUMP = r"""
(() => {
  const s = window.__wbShotAt(-76, 20, -46, 88, 760);
  window.__lastShot = s;
  return s ? s.length : 0;
})()
"""

SAVE = r"""
((a, b) => (window.__lastShot || '').slice(a, b))
"""

TINT = r"""
((hexes) => {
  const V = window.__wbView; const THREE = window.__uni3d.THREE;
  let hit = 0, objs = 0;
  V.scene.traverse(o => {
    if (!o.isMesh || !o.material) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    mats.forEach(m => {
      if (!m.color) return;
      const h = m.color.getHexString();
      if (hexes[h]) { m.color.setHex(hexes[h]); m.needsUpdate = true; hit++; objs += o.isInstancedMesh ? o.count : 1; }
    });
  });
  return JSON.stringify({ mats: hit, inst: objs });
})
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

    async def js(self, expr, by_value=True):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": by_value})
        return r.get("result", {}).get("result", {}).get("value")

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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9987
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    prof = OUT + "\\cdp-tint-" + str(int(time.time()))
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
            await c.js(f"localStorage.setItem('wb_token',{json.dumps(tok)});'ok'")
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?drive=1&land=1&pause=1&tier=high"})
            await c.drain(30)
            print("cam:", await c.js(CAM))
            await c.drain(1.2)

            async def dump(name):
                n = await c.js(DUMP)
                if not n:
                    print("dump fail", name, n)
                    return
                # CDP 一次 returnByValue 传 60–80 KB 的串会被截断，分块取
                parts, step = [], 24000
                for a in range(0, n, step):
                    parts.append(await c.js(f"({SAVE})({a},{a + step})") or "")
                b64 = "".join(parts)
                raw = b64.split("base64,", 1)[1] if "base64," in b64 else b64
                with open(OUT + "\\" + name, "wb") as f:
                    f.write(base64.b64decode(raw))
                print("->", OUT + "\\" + name, len(raw))

            await dump("r126-tint-A.png")
            b = {"24272c": 0xff00ff, "b0b6be": 0x00ffff, "8b9098": 0xffff00}
            print("tintB:", await c.js(f"({TINT})({json.dumps(b)})"))
            await c.drain(0.8)
            await dump("r126-tint-B.png")
            # C 图在 B 图上再染两批：红以外的新色块 = 这两批
            cc = {"9aa0a8": 0x00ff00, "6e747d": 0x0000ff}
            print("tintC:", await c.js(f"({TINT})({json.dumps(cc)})"))
            await c.drain(0.8)
            await dump("r126-tint-C.png")
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
