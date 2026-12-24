"""R124 取证：科幻穿梭机造型（轨道三机位）+ 从地表飞出星球的上行链路。

用法：python scripts\\r124_ship_shot.py --port 9411
产出：$WB_SHOT_DIR（默认 D:\\wbshots）下的 r124-ship-34 / -side / -front / -launch-* 以及
      r124-report.json（含 JS 异常、控制台错误、飞船部件计数、上行各阶段取样）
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
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\wbshots")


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
            self._ev(m)

    def _ev(self, m):
        method = m.get("method")
        p = m.get("params", {})
        if method == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            self.events.append(("exception", (d.get("exception") or {}).get("description") or d.get("text") or "?"))
        elif method == "Runtime.consoleAPICalled":
            if p.get("type") == "error":
                self.events.append(("console.error",
                                    " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]))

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

    async def ev(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("result", {}).get("value")


# 机位：把相机摆到飞船的 3/4 前上、正侧、正前。坐标按 shipGroup 的世界位置 + 船长 L 换算。
# 机位必须由脚本算，不能靠默认轨道相机 —— 那个相机是为了「看整片星系」，飞船只有几个像素。
CAM_EXPR = """(() => {
  const u = window.__uni3d; if (!u) return 'no uni3d';
  const g = u.shipGroup(); const cam = u.camera; const L = u.shipLen() || 10;
  if (!g) return 'no shipGroup';
  window.__wbCamLock = true;                 // 先锁相机，否则主循环下一帧就把机位冲掉（R124 钩子）
  const e = %s;                              // [dx, dy, dz] 以 L 为单位（相对飞船中心）
  const wx = g.getWorldPosition(new u.THREE.Vector3());
  cam.position.set(wx.x + e[0]*L, wx.y + e[1]*L, wx.z + e[2]*L);
  cam.lookAt(wx.x, wx.y + 0.02*L, wx.z);
  cam.near = Math.max(0.05, L*0.01); cam.far = Math.max(cam.far, L*400); cam.updateProjectionMatrix();
  document.querySelectorAll('#hudNav,#sceneDrawer,#spiritPanel,header.topbar,.hud,#hudCtl,#lockBar,.hudctl')
    .forEach(el => { el.style.display = 'none'; });
  let n = 0, vis = 0; g.traverse(o => { if (o.isMesh || o.isSprite) { n++; if (o.visible) vis++; } });
  return JSON.stringify({ parts: n, visible: vis, L: +L.toFixed(2),
    world: [ +wx.x.toFixed(1), +wx.y.toFixed(1), +wx.z.toFixed(1) ],
    cam: [ +cam.position.x.toFixed(1), +cam.position.y.toFixed(1), +cam.position.z.toFixed(1) ],
    scale: +g.scale.x.toFixed(3), inScene: !!g.parent });
})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9411)
    ap.add_argument("--only", default="")
    ap.add_argument("--w", type=int, default=1600)
    ap.add_argument("--h", type=int, default=900)
    args = ap.parse_args()
    OUTDIR.mkdir(parents=True, exist_ok=True)
    only = {s.strip() for s in args.only.split(",") if s.strip()}

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r124-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    report = {}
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
            for m in ("Page.enable", "Runtime.enable", "Network.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.0)
            await c.ev(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")

            async def shot(name):
                s = await c.send("Page.captureScreenshot", {"format": "png"})
                p = OUTDIR / f"r124-{name}.png"
                p.write_bytes(base64.b64decode(s["result"]["data"]))
                print(f"[{name}] -> {p}")
                return str(p)

            # ---- 1) 轨道视角：飞船三机位 ----
            if not only or "ship" in only:
                c.events = []
                await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?pause=1&noauto=1"})
                # 等星图真的建完再摆机位：星星/星体是异步建的，建完前画面是纯黑，
                # 那时算出来的机位只能拍到一个空天区（前两次就是这么截出全黑图的）。
                for _ in range(30):
                    await c.drain(2.0)
                    ready = await c.ev("(()=>{try{const u=window.__uni3d;"
                                       "return u ? (u.targets().length + ':' + u.shipGroup().position.y.toFixed(2)) : 'no';}"
                                       "catch(e){return 'err';}})()")
                    print("   wait:", ready)
                    if ready and ready != "no" and ready != "err" and not ready.startswith("0:"):
                        break
                views = {"ship-34": [1.05, 0.42, 1.15], "ship-side": [0.02, 0.10, 1.55], "ship-front": [0.05, 0.12, 1.75],
                         "ship-top": [0.001, 2.2, 0.001], "ship-sidepure": [-2.0, 0.02, 0.001]}
                for name, ext in views.items():
                    # 机位要在飞船真的摆进场景之后才算得准：星图是异步按需建球体的，
                    # 头几秒 shipGroup 还在原点，机位算出来会对着空天区（截出一张纯黑）。
                    info = ""
                    for _try in range(5):
                        info = await c.ev(CAM_EXPR % json.dumps(ext))
                        if info and '"world":[0,0,0]' not in info.replace(" ", ""):
                            break
                        await c.drain(3.0)
                    await c.drain(1.6)
                    report[name] = {"shot": await shot(name), "info": info,
                                    "exceptions": [e for t, e in c.events if t == "exception"][:3]}
                    print("   info:", info)
                # 部件体检：逐个报几何类型 + 相对机身中心的尺寸（谁立起来、谁太细一眼看到）
                probe = await c.ev("""(() => {
                  const u = window.__uni3d, g = u.shipGroup(), L = u.shipLen();
                  const rows = [];
                  g.children.forEach((o, i) => {
                    if (!o.geometry) { rows.push([i, o.type, 'sprite']); return; }
                    o.geometry.computeBoundingBox();
                    const b = o.geometry.boundingBox, s = new u.THREE.Vector3();
                    b.getSize(s);
                    rows.push([i, o.geometry.type.replace('Geometry',''),
                      'size=' + [s.x, s.y, s.z].map(v => (v / L).toFixed(3)).join('x') + 'L',
                      'pos=' + [o.position.x, o.position.y, o.position.z].map(v => (v / L).toFixed(2)).join(','),
                      o.rotation.x.toFixed(2) + '/' + o.rotation.z.toFixed(2)]);
                  });
                  return JSON.stringify(rows);
                })()""")
                report["parts"] = probe
                print("   parts:", probe)
                # 加力尾焰：把 flame 放大，看喷口与尾焰是否成一体
                await c.ev("(()=>{const g=window.__uni3d.shipGroup();const f=g.userData.flame;"
                           "if(f){f.material.opacity=0.85;f.scale.multiplyScalar(1.35);}return 1;})()")
                await c.ev(CAM_EXPR % json.dumps([1.25, 0.30, -1.05]))
                await c.drain(1.4)
                report["ship-boost"] = {"shot": await shot("ship-boost"),
                                        "exceptions": [e for t, e in c.events if t == "exception"][:3]}

            # ---- 2) 地表 → 飞出星球：分阶段取样 ----
            if not only or "launch" in only:
                c.events = []
                await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?fly=1&land=1&pause=1&noauto=1&tier=high"})
                await c.drain(30)
                st0 = await c.ev("JSON.stringify({air: window.__uni3d.air(), active: !!window.__uni3d.surfScene()})")
                print("   pre-launch:", st0)
                await c.ev("window.__uni3d.launch(); 'ok'")
                # 数值采样（每秒一次）：软渲染只有 0–1 fps，截图会跳到收尾那一帧，
                # 所以"是否真的连续爬升"必须看状态序列，而不是看截图。
                track = []
                for i in range(9):
                    await c.drain(1.0)
                    st = await c.ev("JSON.stringify({ls: window.__uni3d.launchState(), air: window.__uni3d.air(), "
                                    "active: !!window.__uni3d.surfScene(), "
                                    "veil: (document.getElementById('surfVeil')||{}).style ? document.getElementById('surfVeil').style.opacity : ''})")
                    track.append(st)
                    print(f"   t+{i+1}s: {st}")
                report["launch"] = {"track": track}
                marks = [("launch-1", 0.2), ("launch-2", 3.0)]
                for name, wait in marks:
                    await c.drain(wait)
                    report[name] = {"shot": await shot(name)}
                report["launch"]["exceptions"] = [e for t, e in c.events if t == "exception"][:5]
                report["launch"]["console_errors"] = [e for t, e in c.events if t == "console.error"][:5]
    finally:
        proc.kill()
    (OUTDIR / "r124-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
