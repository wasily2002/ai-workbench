"""R122 取证：把页面里实际的商铺带贴图（4 套）与立面贴图导出成 PNG。

为什么需要它：街面定点截图里首层是一条大面积米黄横带，光看渲染图分不清
是"贴图画错了"还是"UV/几何铺错了"。直接取 material.map.image 的 canvas，
一次把成因定死，不再靠猜生成函数。

用法：python scripts\\r122_texdump.py --port 10421
产出：$WB_SHOT_DIR/r122-tex-shop-0..3.png、r122-tex-facade-{glass,stone}-*.png
"""
from __future__ import annotations

import argparse
import asyncio
import base64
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
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\wbshots\shots")
PATH = "/hud/universe3d.html?drive=1&land=1&pause=1&noauto=1&tier=high"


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

    async def ev(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        res = r.get("result", {})
        if res.get("exceptionDetails"):
            return "EXC: " + json.dumps(res["exceptionDetails"])[:400]
        return res.get("result", {}).get("value")


EXPR = r"""
(()=>{
  const out = {};
  const v = window.__wbView, surf = v && v.surface;
  const dump = (tex) => {
    if (!tex || !tex.image) return null;
    const c = tex.image;
    return {w: c.width, h: c.height, url: c.toDataURL ? c.toDataURL('image/png') : null};
  };
  if (surf && surf.shopMeshes) {
    surf.shopMeshes.forEach((mesh, i) => { out['shop' + i] = dump(mesh.material.map); });
  }
  if (surf && surf.bodyMeshes) {
    // 立面：取两套节奏各一张（glass 的 v0/v1）
    out.bodyDump = surf.bodyMeshes.slice(0, 4).map(mm => {
      const tex = mm.material.map;
      return tex && tex.image ? {w: tex.image.width, h: tex.image.height} : null;
    });
    const g = surf.bodyMeshes.find(mm => (mm.material.userData || {}).fac);
    out.facadeCount = surf.bodyMeshes.length;
  }
  out.styles = surf && surf.shopStyles;
  out.facadeHist = surf && surf.facadeHist;
  // 场景清点：所有 InstancedMesh 的 count / 材质基色 / 有无贴图 / 首个实例色 / 世界尺寸
  const inv = [];
  const M = new THREE.Matrix4(), p = new THREE.Vector3(), q2 = new THREE.Quaternion(), s2 = new THREE.Vector3();
  try {
    v.scene.traverse(o => {
      if (!o.isInstancedMesh) return;
      if (o.count < 1) return;
      o.getMatrixAt(0, M); M.decompose(p, q2, s2);
      const mt = o.material || {};
      const ic = o.instanceColor ? [ +o.instanceColor.array[0].toFixed(2), +o.instanceColor.array[1].toFixed(2), +o.instanceColor.array[2].toFixed(2) ] : null;
      inv.push({
        geo: o.geometry.type,
        n: o.count,
        col: mt.color ? '#' + mt.color.getHexString() : null,
        map: !!(mt.map && mt.map.image),
        ic0: ic,
        sz: [ +s2.x.toFixed(1), +s2.y.toFixed(1), +s2.z.toFixed(1) ],
        y: +p.y.toFixed(1),
      });
    });
  } catch (e) { inv.push({ err: String(e).slice(0, 120) }); }
  out.inv = inv;
  return out;
})()
"""


async def main(port: int):
    prof = Path(os.environ.get("TEMP", ".")) / f"r122tex-{port}"
    prof.mkdir(parents=True, exist_ok=True)
    url = f"{BASE}{PATH}"
    proc = subprocess.Popen([
        CHROME, "--headless=new", "--remote-debugging-port=%d" % port,
        f"--user-data-dir={prof}", "--window-size=1600,900",
        "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
        "--hide-scrollbars", "--mute-audio", url,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(60):
            time.sleep(1)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                    tabs = json.loads(r.read().decode())
                for t in tabs:
                    if t.get("type") == "page" and "universe3d" in (t.get("url") or ""):
                        ws_url = t["webSocketDebuggerUrl"]
                        break
                if ws_url:
                    break
            except Exception:
                pass
        if not ws_url:
            print("no page"); return 2
        async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            cdp = CDP(ws)
            await cdp.send("Runtime.enable")
            await cdp.send("Page.enable")
            time.sleep(45)
            res = await cdp.ev(EXPR)
            if isinstance(res, str):
                print(res); return 3
            print("styles:", res.get("styles"), "facadeHist:", res.get("facadeHist"))
            print("facadeCount:", res.get("facadeCount"), "bodyDump:", res.get("bodyDump"))
            inv = res.get("inv") or []
            big = sorted(inv, key=lambda x: -x.get("n", 0))
            print("meshes: %d" % len(inv))
            for it in big:
                print("  ", it)
            for k, val in res.items():
                if not k.startswith("shop") or not val:
                    continue
                b64 = (val.get("url") or "").split(",", 1)[-1]
                p = OUTDIR / f"r122-tex-{k}.png"
                p.write_bytes(base64.b64decode(b64))
                print(f"{k}: {val['w']}x{val['h']} -> {p}")
    finally:
        proc.terminate()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=10421)
    sys.exit(asyncio.run(main(ap.parse_args().port)))
