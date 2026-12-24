"""R117b 取证：把相机钉在某一栋临街楼的正前方，看清"雨棚/灯箱/门洞"到底有没有出挑。

为什么需要它：street 档是**沿街行驶**的视角，两侧立面和视线近乎平行，
1.5 m 的出挑体在画面上只是几条边线，截图上根本判不了"有没有"。
这里直接用 __wbView 把手挑最近的一件雨棚，正对拍摄。

用法：python scripts\\r117_shopfront.py --port 10091
产出：$WB_SHOT_DIR/shot117-shopfront.png（默认 D:\\wbshots\\shots）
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


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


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
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"].get("exceptionDetails", {})
                self.events.append((d.get("exception") or {}).get("description") or d.get("text") or "?")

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
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"].get("exceptionDetails", {})
                self.events.append((d.get("exception") or {}).get("description") or d.get("text") or "?")

    async def ev(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        res = r.get("result", {})
        if res.get("exceptionDetails"):
            return "EXC: " + json.dumps(res["exceptionDetails"])[:300]
        return res.get("result", {}).get("value")


FIND = r"""
(()=>{
  const v = window.__wbView; if (!v) return {err:'no __wbView'};
  const surf = v.surface, kit = surf && surf.streetKit;
  if (!kit || !kit.awn) return {err:'no streetKit'};
  const M = new THREE.Matrix4(), p = new THREE.Vector3(), q = new THREE.Quaternion(), s = new THREE.Vector3();
  const home = (window.__wbSpirit && window.__wbSpirit.home) || {x:9.2,z:74};
  let best = null, bd = 1e9, valid = 0;
  for (let i = 0; i < kit.awn.count; i++) {
    kit.awn.getMatrixAt(i, M); M.decompose(p, q, s);
    if (s.x < 0.01 || p.y < -100) continue;
    valid++;
    const d = Math.hypot(p.x - home.x, p.z - home.z);
    if (d < bd) { bd = d; best = {x:p.x, y:p.y, z:p.z, sx:s.x, sz:s.z}; }
  }
  if (!best) return {err:'no awning', valid};
  return {valid, total: kit.awn.count, awning: best, home};
})()
"""

HOOK = r"""
(()=>{
  const v = window.__wbView, R = window.__wbRenderer;
  const a = window.__shopA; if (!a) return 'no target';
  const STEP = 120;
  // 站到人行道上：地面 + 1.7 m 眼高，沿街偏 9 m、离墙 9 m，斜看这片门脸 —— 这才是"走在街上"看到的剖面
  const gy = a.y - 3.05;
  let cx, cz, ox, oz;
  if (a.sx < a.sz) {                    // 雨棚浅边沿 x -> 立面法向是 x
    const road = Math.round(a.x / STEP) * STEP;
    const dir = (road > a.x) ? 1 : -1;
    cx = a.x + dir * 9; cz = a.z + 9;  ox = -dir * 2; oz = 0;
  } else {
    const road = Math.round(a.z / STEP) * STEP;
    const dir = (road > a.z) ? 1 : -1;
    cz = a.z + dir * 9; cx = a.x + 9;  ox = 0; oz = -dir * 2;
  }
  const cy = gy + 1.7;
  const look = [a.x + ox, a.y - 1.4, a.z + oz];
  if (!R.__shopHooked) {
    const orig = R.render.bind(R);
    R.__shopHooked = 1;
    R.render = function (sc, cam) {
      cam.position.set(cx, cy, cz);
      cam.lookAt(look[0], look[1], look[2]);
      orig(sc, cam);
    };
  }
  const css = document.createElement('style');
  css.textContent = '.hud,#sceneDrawer,#spiritPanel,header.topbar,.hudctl,#hudNav{display:none!important}';
  document.head.appendChild(css);
  return JSON.stringify({cam:[cx, cy, cz], look});
})()
"""


DIAG = r"""
(()=>{
  const v = window.__wbView, kit = v.surface && v.surface.streetKit, a = window.__shopA;
  const B = v.surface.buildings || [];
  const out = { nStreet: kit.nStreet, nAll: kit.awn.count, buildings: B.length };
  // 目标雨棚属于哪栋楼（按中心最近）
  let own = null, bd = 1e9;
  for (const b of B) {
    const d = Math.hypot(b.x - a.x, b.z - a.z);
    if (d < bd) { bd = d; own = b; }
  }
  out.own = own ? { x: +own.x.toFixed(1), z: +own.z.toFixed(1), hw: +own.hw.toFixed(1),
                    hd: +own.hd.toFixed(1), h: +own.h.toFixed(1), dir: own.dir, base: own.base } : null;
  // 关键：InstancedMesh 的最终世界变换 = matrixWorld × instanceMatrix。
  // 父组若带了平移/缩放，实例就会被整体搬走 —— 单独克隆到场景根时看不见这件事。
  const f = (m) => m.elements.map(v => +v.toFixed(2));
  out.awnWorld = f(kit.awn.matrixWorld);
  out.awnParentWorld = kit.awn.parent ? f(kit.awn.parent.matrixWorld) : null;
  out.awnParentParent = kit.awn.parent && kit.awn.parent.parent ? f(kit.awn.parent.parent.matrixWorld) : null;
  // 相机 -> 雨棚这条视线，被哪栋楼挡住？（用楼的水平 AABB 做段-盒相交，不再依赖射线）
  const cam = window.__wbView.camera;
  if (cam) {
    const P = cam.position, T = { x: a.x, y: a.y, z: a.z };
    const hits = [];
    for (const b of B) {
      if (b === own) continue;
      const x0 = b.x - b.hw - 0.2, x1 = b.x + b.hw + 0.2;
      const z0 = b.z - b.hd - 0.2, z1 = b.z + b.hd + 0.2;
      // 2D 线段与矩形的 slab 相交参数 t
      let t0 = 0, t1 = 1, ok = true;
      for (const [p, d, lo, hi] of [[P.x, T.x - P.x, x0, x1], [P.z, T.z - P.z, z0, z1]]) {
        if (Math.abs(d) < 1e-6) { if (p < lo || p > hi) { ok = false; break; } continue; }
        let ta = (lo - p) / d, tb = (hi - p) / d;
        if (ta > tb) { const tt = ta; ta = tb; tb = tt; }
        t0 = Math.max(t0, ta); t1 = Math.min(t1, tb);
        if (t0 > t1) { ok = false; break; }
      }
      if (ok && t1 > 0.02) hits.push({ d: +Math.hypot(T.x - P.x, T.z - P.z).toFixed(1),
                                       h: +b.h.toFixed(0), dir: b.dir });
    }
    out.blockers = hits;
  }
  return JSON.stringify(out);
})()
"""


ISOLATE = r"""
(()=>{
  const v = window.__wbView, kit = v.surface.streetKit;
  const M = new THREE.Matrix4(), p = new THREE.Vector3(), q = new THREE.Quaternion(), s = new THREE.Vector3();
  const ys = [], xs = [];
  for (let i = 0; i < kit.awn.count; i++) {
    kit.awn.getMatrixAt(i, M); M.decompose(p, q, s);
    if (s.x < 0.01 || p.y < -100) continue;
    ys.push(+p.y.toFixed(1)); xs.push(+p.x.toFixed(1));
  }
  ys.sort((a,b)=>a-b); xs.sort((a,b)=>a-b);
  const hist = {};
  ys.forEach(y => { hist[y] = (hist[y]||0)+1; });
  const out = { n: ys.length, yMin: ys[0], yMed: ys[ys.length>>1], yMax: ys[ys.length-1],
                yHist: Object.entries(hist).sort((a,b)=>b[1]-a[1]).slice(0,5),
                xMin: xs[0], xMax: xs[xs.length-1] };
  // 只留雨棚：把场景其它东西全藏掉，克隆一份 awn 挂到场景根
  const keep = [];
  v.scene.children.slice().forEach(ch => {
    if (ch.isLight) return;
    if (ch.visible === false) return;
    ch.visible = false; keep.push(ch);
  });
  const clone = new THREE.InstancedMesh(kit.awn.geometry, kit.awn.material.clone(), kit.awn.count);
  clone.instanceMatrix.copy(kit.awn.instanceMatrix);
  if (kit.awn.instanceColor) { clone.instanceColor = kit.awn.instanceColor.clone(); }
  clone.frustumCulled = false;
  clone.instanceMatrix.needsUpdate = true;
  v.scene.add(clone);
  out.hidden = keep.length; out.lights = v.scene.children.filter(c => c.isLight).length;
  out.clone = true;
  return JSON.stringify(out);
})()
"""


PROJECT = r"""
(()=>{
  const v = window.__wbView, a = window.__shopA, cam = v.camera;
  const p = new THREE.Vector3(a.x, a.y, a.z).project(cam);
  const W = window.innerWidth, H = window.innerHeight;
  // 同时把雨棚两端也投出来，得到屏幕上的矩形范围
  const e1 = new THREE.Vector3(a.x, a.y, a.z).project(cam);
  return JSON.stringify({ ndc: [+p.x.toFixed(3), +p.y.toFixed(3), +p.z.toFixed(3)],
                          px: [Math.round((p.x * 0.5 + 0.5) * W), Math.round((-p.y * 0.5 + 0.5) * H)],
                          size: [W, H], camPos: cam.position.toArray().map(n => +n.toFixed(1)) });
})()
"""

MARK = r"""
(()=>{
  const kit = window.__wbView.surface.streetKit;
  kit.awn.material.color.setHex(0xff00ff);
  kit.awn.material.emissive = new THREE.Color(0xff00ff);
  kit.awn.material.emissiveIntensity = 1.0;
  kit.awn.material.needsUpdate = true;
  return 'marked';
})()
"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=10091)
    ap.add_argument("--w", type=int, default=1600)
    ap.add_argument("--h", type=int, default=900)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r117-' + str(int(time.time())))}",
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
            for m in ("Page.enable", "Runtime.enable", "Network.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.ev(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")
            await c.send("Page.navigate", {"url": BASE + PATH})
            await c.drain(24)
            found = await c.ev(FIND)
            print("find:", found)
            if not isinstance(found, dict) or found.get("err"):
                return 3
            await c.ev("window.__shopA = " + json.dumps(found["awning"]) + "; 'ok'")
            print("hook:", await c.ev(HOOK))
            await c.drain(5)
            print("project:", await c.ev(PROJECT))
            shot = await c.send("Page.captureScreenshot", {"format": "png"})
            out = OUTDIR / "shot117-shopfront.png"
            out.write_bytes(base64.b64decode(shot["result"]["data"]))
            print("shot:", out, out.stat().st_size, "bytes")
            print("mark:", await c.ev(MARK))
            await c.drain(4)
            shotm = await c.send("Page.captureScreenshot", {"format": "png"})
            outm = OUTDIR / "shot117-awnmark.png"
            outm.write_bytes(base64.b64decode(shotm["result"]["data"]))
            print("shotm:", outm, outm.stat().st_size, "bytes")
            print("diag:", await c.ev(DIAG))
            await c.drain(2)
            print("isolate:", await c.ev(ISOLATE))
            await c.drain(4)
            shot2 = await c.send("Page.captureScreenshot", {"format": "png"})
            out2 = OUTDIR / "shot117-awnonly.png"
            out2.write_bytes(base64.b64decode(shot2["result"]["data"]))
            print("shot2:", out2, out2.stat().st_size, "bytes")
            await c.drain(2)
            print("exceptions:", c.events[:3])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
