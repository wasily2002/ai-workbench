"""R120 车身近景取证：玩家车摆到原点、停主循环、按固定机位各渲一帧。

用法：python scripts\\r120_car_shot.py --port 10231
产出：$WB_SHOT_DIR/shot120-car-<机位>.png

R119 那版四个机位（3.0–6.4 m）全部拍满了整块屏幕 —— 车长 4.4 m，6.4 m 处横向正好
铺满 94% 画面，判不了轮廓。这版把距离拉到 9–12 m（整车带余量），另外加一个
2.2 m 的轮拱特写（看轮拱开口、轮胎齐平、轮辋/轮心三层）。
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
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\tmp-wb")

# (名字, 相机 xyz, 注视点 xyz)。车头朝 -Z、车在原点。
VIEWS = [
    ("side", [11.4, 1.75, 0.2], [0, 0.80, 0]),
    ("front34", [6.6, 2.55, -9.4], [0, 0.75, 0]),
    ("rear34", [7.2, 2.35, 9.0], [0, 0.75, 0]),
    ("low", [5.8, 0.55, -6.2], [0, 0.62, 0]),
    ("arch", [2.05, 0.62, -3.05], [0.80, 0.36, -1.45]),
]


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


SETUP = """(()=>{
  const v = window.__wbView, R = window.__wbRenderer;
  if (!v || !R) return 'no view';
  const m = v.surface.carMesh;
  if (!m) return 'no carMesh';
  R.setAnimationLoop(null);
  // R120：setAnimationLoop(null) 只停 three 自己的循环，这个页面还有一条独立的
  // requestAnimationFrame 主干（驾驶/物理/相机每帧覆盖），所以上一版拍到的其实是
  // 跟车相机的默认画面。直接把 rAF 掐掉，再手渲一帧，framebuffer 才不会被下一帧顶掉。
  window.__wbRAF = window.requestAnimationFrame;
  window.requestAnimationFrame = () => 0;
  // 藏掉 HUD（左下面板、右下三钮、顶栏）：近景里它们会压住车身
  for (const sel of ['.hud', '.hudctl', 'header.topbar', '#hudNav', '#sceneDrawer', '#spiritPanel']) {
    const e = document.querySelector(sel); if (e) e.style.display = 'none';
  }
  m.visible = true;
  // 车原来挂在 local 组下面（组本身带偏移/缩放），直接设 position 不是世界坐标。
  // 先 attach 到 scene 再摆位，机位才和世界坐标对得上。
  v.scene.attach(m);
  m.position.set(0, 0.02, 0);
  m.rotation.set(0, 0, 0);
  m.updateMatrixWorld(true);
  // 棚拍：只留灯光和这一辆车，背景换成中性灰 —— 判"几何有没有做对"不需要街景干扰。
  window.__hidden = [];
  for (const ch of v.scene.children) {
    if (ch === m || ch.isLight) continue;
    if (ch.visible) { ch.visible = false; window.__hidden.push(ch); }
  }
  v.scene.fog = null;
  v.scene.background = new THREE.Color(0x8d939c);
  window.__carShot = (cx, cy, cz, tx, ty, tz) => {
    // 驾驶档相机挂在载具 rig 下面（父级带 pitch/roll），直接设 position 是父空间坐标，
    // 上一版拍出来整个世界是倒挂的。先把相机挂回 scene 再摆位。
    if (v.camera.parent && v.camera.parent !== v.scene) v.scene.attach(v.camera);
    v.camera.up.set(0, 1, 0);
    v.camera.position.set(cx, cy, cz);
    v.camera.lookAt(tx, ty, tz);
    v.camera.updateMatrixWorld(true);
    R.render(v.scene, v.camera);
    return [v.camera.position.x, v.camera.position.y, v.camera.position.z];
  };
  return 'ok';
})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=10231)
    ap.add_argument("--tier", default="high")
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=720)
    ap.add_argument("--tint", action="store_true")
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r120-' + str(int(time.time())))}",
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
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'", "returnByValue": True})
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?drive=1&land=1&pause=1&noauto=1&tier=" + args.tier})
            await c.drain(28)
            setup = await c.send("Runtime.evaluate", {"expression": SETUP, "returnByValue": True})
            print("setup:", setup.get("result", {}).get("result", {}).get("value"))
            if args.tint:
                tnt = await c.send("Runtime.evaluate", {"expression": """(()=>{
  // 染色诊断：把车身里每种材质（按当前颜色）换成一个刺眼的纯色，看画面里那块东西到底是谁。
  const v = window.__wbView, m = v.surface.carMesh;
  const PAL = [0xff00ff, 0xff2200, 0x00ff44, 0xffee00, 0x00ffff, 0xff8800, 0x8800ff, 0x00ff00];
  const seen = new Map(), out = [];
  m.traverse(o => {
    if (!o.material || !o.material.color) return;
    const k = o.material.color.getHexString();
    if (!seen.has(k)) { seen.set(k, PAL[seen.size % PAL.length]); }
    o.material = o.material.clone();
    o.material.color.setHex(seen.get(k));
    o.material.map = null;
    o.material.emissive && o.material.emissive.setHex(0x000000);
    out.push(k + '->' + seen.get(k).toString(16));
  });
  const R = window.__wbRenderer, L = window.__wbLast;
  if (R && L) { R.render(L.scene, L.camera); }
  return JSON.stringify(out);
})()""", "returnByValue": True})
                print("tint:", tnt.get("result", {}).get("result", {}).get("value"))
            probe = await c.send("Runtime.evaluate", {"expression": """(()=>{
  const v = window.__wbView, C = v.camera;
  const p = C.parent;
  return JSON.stringify({
    type: C.type, parent: p && (p.type + ':' + (p.name || '')), scale: [C.scale.x, C.scale.y, C.scale.z],
    up: [C.up.x, C.up.y, C.up.z], pos: [C.position.x, C.position.y, C.position.z],
    world: C.matrixWorld.elements.map(n => +n.toFixed(3)), fov: C.fov,
    rendererCam: !!window.__wbRenderer, near: C.near, far: C.far,
  });
})()""", "returnByValue": True})
            print("probe:", probe.get("result", {}).get("result", {}).get("value"))
            for name, cam, tgt in VIEWS:
                expr = f"JSON.stringify(window.__carShot({cam[0]},{cam[1]},{cam[2]},{tgt[0]},{tgt[1]},{tgt[2]}))"
                r = await c.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                await c.drain(0.5)
                shot = await c.send("Page.captureScreenshot", {"format": "png"})
                out = OUTDIR / f"shot120-car-{name}.png"
                out.write_bytes(base64.b64decode(shot["result"]["data"]))
                print(f"[{name}] {r.get('result', {}).get('result', {}).get('value')} -> {out}")
                if name == "side":
                    pb = await c.send("Runtime.evaluate", {"expression": """(()=>{
  const C = window.__wbView.camera, S = window.__wbView.scene;
  return JSON.stringify({pos: [C.position.x, C.position.y, C.position.z], auto: C.matrixAutoUpdate,
    world: C.matrixWorld.elements.map(n => +n.toFixed(3)),
    sceneScale: [S.scale.x, S.scale.y, S.scale.z], sceneRot: [S.rotation.x, S.rotation.y, S.rotation.z],
    kids: S.children.length});
})()""", "returnByValue": True})
                    print("post:", pb.get("result", {}).get("result", {}).get("value"))
            if c.events:
                print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
