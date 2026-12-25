"""R128d：精灵实体化 + 新建楼立面米制 取证。

验三件事：
1. 精灵不再是发光球：近景里能看出身高参照（长袍/兜帽/脸/飘带/脚下光晕）
2. 新建楼的窗户尺度正常（一张立面图按 20–26 m 铺，不是按 3.4 m 铺成密格窗）
3. 精灵有朝向（走向工地时面朝前方，yaw 随位移变）

用法：python scripts\\r128d_spirit.py --port 9487
产出：D:\\wbshots\\r128d-idle.png（待命近景）、r128d-work.png（施工近景）、
      r128d-done.png（完工近景）、r128d-bld.png（新楼立面）
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\tmp-wb")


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
        if m.get("method") == "Runtime.exceptionThrown":
            d = m.get("params", {}).get("exceptionDetails", {})
            self.events.append((d.get("exception") or {}).get("description") or d.get("text") or "?")

    async def drain(self, sec):
        end = time.time() + sec
        while time.time() < end:
            try:
                m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=max(0.05, end - time.time())))
                self._ev(m)
            except Exception:
                break

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("result", {}).get("value")


SURF = "(()=>{try{const s=window.__uni3d.surface();return JSON.stringify({mode:s.mode,active:!!s.active})}catch(e){return String(e)}})()"
POS = "(()=>{try{return JSON.stringify(window.__wbSpirit.pos())}catch(e){return String(e)}})()"
STATE = "(()=>{try{const sp=window.__wbSpirit;return JSON.stringify({st:sp.state(),pos:sp.pos()})}catch(e){return String(e)}})()"

ENTER_SURF = """(()=>{try{
  const u=window.__uni3d, s=u.surface();
  if(s.active) return 'already';
  const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
  if(!ts.length) return 'no-world';
  const t=ts[0]; u.enterSurface(t); return 'enter:'+t.name;
}catch(e){return String(e)}})()"""

PLAN_GO = """(()=>{try{
  const bs=[...document.querySelectorAll('.plan .pbtn, .plan button')];
  const b=bs.find(x=>/就这么做/.test(x.textContent||''));
  if(!b) return 'no-plan-btn';
  b.click(); return 'clicked';
}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9487)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    ap.add_argument("--dist", type=float, default=6.5)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r128d-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def takepic(c, js_expr, name):
        url = await c.js(js_expr)
        if isinstance(url, str) and url.startswith("data:image"):
            p = OUTDIR / f"r128d-{name}.png"
            p.write_bytes(base64.b64decode(url.split(",", 1)[1]))
            print(f"[{name}] -> {p}")
            return p
        print(f"[{name}]", str(url)[:160])
        return None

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
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")
            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high&land=1"})
            await c.drain(22)

            for _ in range(14):
                if "ground" in str(await c.js(SURF)):
                    break
                print("enter:", await c.js(ENTER_SURF))
                await c.drain(3.0)
            for _ in range(20):
                if "ground" in str(await c.js(SURF)):
                    break
                await c.drain(1.0)
            print("surf:", await c.js(SURF))
            await c.drain(2.0)
            print("idle:", await c.js(POS))

            # ---- 1) 待命近景：看得清角色本体吗 ----
            await takepic(c, "(()=>{try{const r=window.__wbSpiritPortrait(3.4,760);"
                             "return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()", "idle")
            # 特写：眼/兜帽缺口在 3.4 m 下只有几十像素，这张是给"有没有脸"下结论的
            await takepic(c, "(()=>{try{const r=window.__wbSpiritPortrait(1.55,760);"
                             "return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()", "face")

            # ---- 2) 让它盖楼，施工中再拍 ----
            await c.js("(()=>{try{window.__wbSpirit.open(true);return 1}catch(e){return String(e)}})()")
            await c.drain(1.4)
            await c.js("(()=>{try{window.__wbSpirit.handle('在街上盖一栋 40 米的楼');return 1}"
                       "catch(e){return String(e)}})()")
            await c.drain(3.2)
            print("plan:", await c.js(PLAN_GO))
            seen = []
            at_work = None
            for _ in range(60):
                st = json.loads(await c.js(STATE) or "{}")
                seen.append(st.get("st"))
                if st.get("st") == "work" and st.get("pos"):
                    at_work = st
                    break
                await c.drain(0.12)
            print("seen:", seen)
            print("work:", json.dumps(at_work, ensure_ascii=False))
            if at_work:
                await takepic(c, "(()=>{try{const r=window.__wbSpiritPortrait(4.0,760);"
                                 "return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()", "work")

            # ---- 3) 等完工，拍角色 + 新楼 ----
            for _ in range(50):
                st = json.loads(await c.js(STATE) or "{}")
                if st.get("st") in ("done", "idle"):
                    break
                await c.drain(0.4)
            await c.drain(1.2)
            print("after:", await c.js(STATE))
            q2 = json.loads(await c.js(POS) or "{}")
            if q2:
                await takepic(c, "(()=>{try{const r=window.__wbSpiritPortrait(3.8,760);"
                                 "return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()", "done")
            bld = await c.js("(()=>{try{const b=window.__wbSpirit.blds();"
                             "return JSON.stringify(b[b.length-1]||null)}catch(e){return String(e)}})()")
            print("bld:", bld)
            bj = json.loads(bld or "null") if isinstance(bld, str) and bld.startswith("{") else None
            if bj:
                await takepic(c, f"(()=>{{try{{const r=window.__wbShotAt({bj['x']},{bj['h'] * 0.55},"
                                 f"{bj['z']},{max(46, bj['h'] * 1.5)},760);return typeof r==='string'?r:''}}"
                                 f"catch(e){{return 'ERR:'+e.message}}}})()", "bld")
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
