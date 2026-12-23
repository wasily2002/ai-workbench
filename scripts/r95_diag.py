"""R95 诊断：街道全黑到底是哪一步造成的。逐项关闭再截图对比。

A 原样 / B 关 environment / C 关 toneMapping / D 关 worldUV 材质 / E 打印材质状态
"""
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
  const out = {};
  try {
    const u = window.__uni3d;
    const s = u.surfScene();
    out.sceneChildren = s ? s.children.length : -1;
    out.env = s && s.environment ? 'set' : 'null';
    const mats = [];
    if (s) s.traverse(o => { if (o.material) mats.push(o.material); });
    out.materialCount = mats.length;
    const byType = {};
    for (const m of mats) byType[m.type] = (byType[m.type] || 0) + 1;
    out.byType = byType;
    const pbr = mats.filter(m => m.userData && m.userData.pbrName);
    out.pbr = pbr.slice(0, 4).map(m => ({
      name: m.userData.pbrName,
      hasMap: !!m.map, mapReady: !!(m.map && m.map.userData && m.map.userData.ready),
      hasNormal: !!m.normalMap, hasRough: !!m.roughnessMap,
      color: m.color ? m.color.getHexString() : null,
    }));
    const fac = mats.find(m => m.userData && m.userData.worldUV);
    out.facade = fac ? { hasMap: !!fac.map, mapReady: !!(fac.map && fac.map.image), worldUV: fac.userData.worldUV } : null;
    out.renderer = {
      tone: window.__wbRenderer ? window.__wbRenderer.toneMapping : null,
      outEnc: window.__wbRenderer ? (window.__wbRenderer.outputEncoding !== undefined ? window.__wbRenderer.outputEncoding : 'n/a') : null,
      shadow: window.__wbRenderer ? window.__wbRenderer.shadowMap.enabled : null,
      textures: window.__wbRenderer ? window.__wbRenderer.info.memory.textures : null,
      calls: window.__wbRenderer ? window.__wbRenderer.info.render.calls : null,
      tris: window.__wbRenderer ? window.__wbRenderer.info.render.triangles : null,
    };
    out.tier = u.surface ? null : null;
  } catch (e) { out.err = String(e); }
  return JSON.stringify(out);
})()"""


class CDP:
    def __init__(self, ws):
        self.ws, self.mid, self.events = ws, 0, []

    async def send(self, method, params=None):
        self.mid += 1
        await self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == self.mid:
                return m
            self._ev(m)

    def _ev(self, m):
        if m.get("method") == "Runtime.exceptionThrown":
            d = m.get("params", {}).get("exceptionDetails", {})
            self.events.append(("exception", (d.get("exception") or {}).get("description") or d.get("text")))
        elif m.get("method") == "Runtime.consoleAPICalled" and m["params"].get("type") in ("error", "warning"):
            self.events.append(("console", " ".join(str(a.get("value", a.get("description", ""))) for a in m["params"].get("args", []))[:400]))

    async def drain(self, secs):
        end = time.time() + secs
        while True:
            left = end - time.time()
            if left <= 0:
                return
            try:
                m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=left))
            except asyncio.TimeoutError:
                return
            self._ev(m)


async def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9411
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        BASE + "/api/auth/login", data=json.dumps({"username": "r89demo", "password": "r89-demo-pass"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST"), timeout=60).read().decode())["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={port}", f"--user-data-dir=D:\\tmp-wb\\cdp-diag-{int(time.time())}",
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
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.0)
            await c.send("Runtime.evaluate", {"expression": f"localStorage.setItem('wb_token',{json.dumps(tok)});'ok'", "returnByValue": True})
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?drive=1&land=1&pause=1"})
            await c.drain(28)
            r = await c.send("Runtime.evaluate", {"expression": PROBE, "returnByValue": True})
            print("STATE:", r.get("result", {}).get("result", {}).get("value"))
            for t, e in c.events[-12:]:
                print("  EV", t, e[:200])

            async def shot(tag):
                s = await c.send("Page.captureScreenshot", {"format": "png"})
                (OUT / f"diag-{tag}.png").write_bytes(base64.b64decode(s["result"]["data"]))
                print("  shot", tag)

            await shot("A-asis")
            await c.send("Runtime.evaluate", {"expression": "(()=>{const u=window.__uni3d,s=u.surfScene();s.environment=null;s.traverse(o=>{if(o.material){o.material.needsUpdate=true;}});return 'ok';})()", "returnByValue": True})
            await c.drain(6)
            await shot("B-noenv")
            await c.send("Runtime.evaluate", {"expression": "(()=>{window.__wbRenderer.toneMapping=0;window.__uni3d.surfScene().traverse(o=>{if(o.material)o.material.needsUpdate=true;});return 'ok';})()", "returnByValue": True})
            await c.drain(6)
            await shot("C-notone")
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
