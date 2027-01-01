"""R134 街景取证：找最近的市政路牌，用 spShotAt 近景拍牌面，验证贴图与朝向。

用法：
  python scripts/r134_street.py --port 9680
产物：D:\\wbshots\\r134-sign.png / r134-street.png
"""
import argparse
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
OUTDIR = Path(r"D:\wbshots")
OUTDIR.mkdir(parents=True, exist_ok=True)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

# 最近的一块路牌：sign 是 InstancedMesh（PlaneGeometry），直接从地表场景里按几何类型捞
FIND_SIGN = r"""(()=>{try{
  const sc = window.__uni3d.surfScene();
  const T = window.__uni3d.THREE;
  const p = window.__uni3d.pos ? null : null;
  const m = new T.Matrix4(), v = new T.Vector3();
  let best = null;
  sc.traverse(o => {
    if (!o.isInstancedMesh || !o.geometry || !o.geometry.parameters) return;
    if (o.geometry.type !== 'PlaneGeometry') return;
    if (!o.count || o.count < 3) return;
    for (let i = 0; i < Math.min(o.count, 260); i++) {
      o.getMatrixAt(i, m); v.setFromMatrixPosition(m);
      if (Math.abs(v.y) < 1) continue;
      if (!best) best = { x: v.x, y: v.y, z: v.z };
    }
  });
  return best ? JSON.stringify(best) : 'none';
}catch(e){return 'ERR:'+e.message}})()"""

SURF = "(()=>{try{const s=window.__uni3d.surface();return JSON.stringify({mode:s.mode,active:!!s.active})}catch(e){return String(e)}})()"

ENTER_SURF = """(()=>{try{
  const u=window.__uni3d, s=u.surface();
  if(s.active) return 'already';
  const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
  if(!ts.length) return 'no-world';
  const t=ts[0]; u.enterSurface(t); return 'enter:'+t.name;
}catch(e){return String(e)}})()"""


def api(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.mid = 0
        self.events = []

    async def send(self, method, params=None):
        self.mid += 1
        await self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("method"):
                if msg["method"] == "Runtime.exceptionThrown":
                    self.events.append(msg["params"])
                continue
            if msg.get("id") == self.mid:
                return msg.get("result")

    async def js(self, expr, timeout=90):
        r = await self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
            "timeout": int(timeout * 1000),
        })
        return (r.get("result") or {}).get("value")

    async def drain(self, sec):
        """让页面跑 sec 秒（headless 只有 0.2~4 fps，必须靠睡时间来推进帧）"""
        end = time.time() + sec
        while time.time() < end:
            try:
                await asyncio.wait_for(self.ws.recv(), timeout=0.2)
            except asyncio.TimeoutError:
                pass
            except Exception:
                return


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9680)
    ap.add_argument("--w", type=int, default=768)
    ap.add_argument("--h", type=int, default=432)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             "--disable-dev-shm-usage", "--renderer-process-limit=1",
                             "--js-flags=--max-old-space-size=512",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r134-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def targets():
        with urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/list", timeout=10) as r:
            return json.loads(r.read().decode())

    tg = []
    for _ in range(40):
        try:
            tg = [t for t in targets() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if tg:
                break
        except Exception:
            pass
        time.sleep(0.5)
    if not tg:
        proc.kill()
        raise SystemExit("CDP 没起来")

    # ping_interval=None：headless 页面在地表重构建时主线程会卡十几秒，回的 pong 晚于默认
    # 20 s 心跳就被判死、WebSocket 断掉（报 no close frame received）。关掉心跳后稳定。
    async with websockets.connect(tg[0]["webSocketDebuggerUrl"], max_size=64 << 20,
                                  ping_interval=None, ping_timeout=None) as ws:
        c = CDP(ws)
        await c.send("Page.enable")
        await c.send("Runtime.enable")
        await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 1")
        await c.js("(()=>{try{window.__wbShotAtOut='';}catch(e){};return 1})()")

        n = 0
        for _ in range(3):
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high&land=1"})
            await c.drain(18)
            for _ in range(35):
                n = await c.js("(()=>{try{return (window.__uni3d&&(window.__uni3d.targets()||[]).length)||0}catch(e){return 0}})()")
                if n:
                    break
                await c.drain(2.0)
            if n:
                break
        print("ready:", n)

        # 进地表
        for _ in range(26):
            s = str(await c.js(SURF))
            if "ground" in s:
                break
            if "descent" in s:
                await c.drain(3.5)
                continue
            await c.js(ENTER_SURF)
            await c.drain(3.5)
        print("surf:", await c.js(SURF))
        await c.drain(2.0)

        raw = str(await c.js(FIND_SIGN))
        print("sign:", raw)
        if raw.startswith("{"):
            await c.js(f"window.__r134sign = {raw}; 1")

        async def shot(js_expr, name):
            url = await c.js(js_expr)
            if not isinstance(url, str) or not url.startswith("data:image"):
                print(f"[{name}] SKIP {url!r}")
                return
            raw = base64.b64decode(url.split(",", 1)[1])
            (OUTDIR / f"r134-{name}.png").write_bytes(raw)
            print(f"[{name}] -> {OUTDIR / ('r134-' + name + '.png')}")

        # 近景牌面（4.2 m）
        await shot(
            "(()=>{try{const p=window.__r134sign;if(!p)return 'no-sign';"
            "return window.__wbShotAt(p.x,p.y,p.z,4.2,760)}catch(e){return 'ERR:'+e.message}})()",
            "sign")
        # 街道中景（22 m）
        await shot(
            "(()=>{try{const p=window.__r134sign;if(!p)return 'no-sign';"
            "return window.__wbShotAt(p.x,p.y,p.z,22,760)}catch(e){return 'ERR:'+e.message}})()",
            "street")
        print("exceptions:", c.events[:3])

    proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
