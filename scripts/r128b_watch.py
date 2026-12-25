"""R128b：精灵施工跟随镜头取证。

验三件事：
1. 星系图「图随镜头旋转」后仍是 15 个点、点击能锁定（回归）
2. 精灵面板出现「去看它干活」，且只有精灵在干活时才该点
3. 点下去后玩家真的被摆到工地外 26 m、面朝工地

用法：python scripts\\r128b_watch.py --port 9446
产出：D:\\wbshots\\r128b-watch-plan.png（预演卡）、r128b-watch-work.png（工地现场）、
      r128b-watch-done.png（结果帧）、r128b-map-rot.png（星系图旋转回归）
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


SURF = "(()=>{try{const s=window.__uni3d.surface();return JSON.stringify({mode:s.mode,active:!!s.active,px:+(s.px||0).toFixed(2),pz:+(s.pz||0).toFixed(2),yaw:+(s.yaw||0).toFixed(3)})}catch(e){return String(e)}})()"

WATCH_STATE = """(()=>{try{
  const wk=document.getElementById('spWatch');
  const sp=window.__wbSpirit;
  const w=sp.watch();
  return JSON.stringify({btn:!!wk,disabled:wk?!!wk.disabled:null,
    label:wk?wk.textContent:'',state:sp.state(),watch:w||null,
    line:(document.getElementById('spWorldTxt')||{}).textContent||''});
}catch(e){return String(e)}})()"""

# 点「就这么做」：按钮是动态创建的 .pbtn.primary，按文案命中
PLAN_GO = """(()=>{try{
  const bs=[...document.querySelectorAll('.plan .pbtn, .plan button')];
  const b=bs.find(x=>/就这么做/.test(x.textContent||''));
  if(!b) return 'no-plan-btn:'+bs.map(x=>x.textContent).join('|');
  b.click(); return 'clicked';
}catch(e){return String(e)}})()"""

# 点「去看它干活」：真实 click，走 UI
WATCH_CLICK = """(()=>{try{
  const b=document.getElementById('spWatch'); if(!b) return 'no-btn';
  b.click(); return 'clicked';
}catch(e){return String(e)}})()"""

# 跟拍镜头：相机是否离开玩家、朝向是否指向工地
FOLLOW_CHECK = """(()=>{try{
  const u=window.__uni3d, sp=window.__wbSpirit;
  const s=u.surface(), sc=u.surfaceCam(), w=sp.watch();
  const p=sc&&sc.p?sc.p:[0,0,0];
  return JSON.stringify({follow:sp.follow(), cam:[p[0],p[1],p[2]], hits:window.__followHit||0,
    camGap:+Math.hypot(p[0]-s.px, p[2]-s.pz).toFixed(1), watch:w,
    px:+s.px.toFixed(1), pz:+s.pz.toFixed(1)});
}catch(e){return String(e)}})()"""

# 进地表：必须给 enterSurface 一颗 world 目标（不传参只 toast「先锁定一颗星体」）
ENTER_SURF = """(()=>{try{
  const u=window.__uni3d, s=u.surface();
  if(s.active) return 'already';
  const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
  if(!ts.length) return 'no-world';
  const t=ts[0]; u.enterSurface(t); return 'enter:'+t.name;
}catch(e){return String(e)}})()"""

CLICK_HIT = """(()=>{try{
  const hits=window.__wbRouteHits(); if(!hits||!hits.length) return 'no-hits';
  const cv=document.getElementById('routeMap'); const r=cv.getBoundingClientRect();
  const h=hits[0];
  cv.dispatchEvent(new MouseEvent('click',{bubbles:true,
    clientX:r.left+h.x*(r.width/cv.width), clientY:r.top+h.y*(r.height/cv.height)}));
  return h.t.name;
}catch(e){return String(e)}})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9446)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    args = ap.parse_args()

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r128b-' + str(int(time.time())))}",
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
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")

            async def shot(name, clip=None):
                p = OUTDIR / f"r128b-{name}.png"
                params = {"format": "png"}
                if clip:
                    params["clip"] = dict(clip, scale=2)
                r = await c.send("Page.captureScreenshot", params)
                p.write_bytes(base64.b64decode(r["result"]["data"]))
                print(f"[{name}] -> {p}")

            await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=high&land=1"})
            await c.drain(22)

            # ---- 1) 进地表（?fly 深链不代表已落地：必须给 enterSurface 一颗 world 目标）----
            print("surf0:", await c.js(SURF))
            for _ in range(14):
                s = str(await c.js(SURF))
                if "ground" in s:
                    break
                print("enter:", await c.js(ENTER_SURF))
                await c.drain(3.0)
            print("surf1:", await c.js(SURF))
            # 落地后等场景真正可操作（楼群已建、精灵已 boot）
            for _ in range(20):
                s = str(await c.js(SURF))
                if "ground" in s and "no-world" not in s:
                    break
                await c.drain(1.0)
            print("surf1b:", await c.js(SURF))

            # ---- 2) 开精灵面板，让它盖一栋楼 ----
            await c.js("(()=>{try{window.__wbSpirit.open(true);return 1}catch(e){return String(e)}})()")
            await c.drain(1.6)
            print("before:", await c.js(WATCH_STATE))
            await c.js("(()=>{try{window.__wbSpirit.handle('在街上盖一栋 40 米的楼');return 1}catch(e){return String(e)}})()")
            await c.drain(1.1)     # 预演卡是 460 ms 后才挂上去，点早了没有按钮
            await c.drain(2.2)
            r1 = await c.js(PLAN_GO)
            print("plan:", r1)
            if str(r1).startswith("no-plan-btn"):
                # 预演卡没挂上（面板还没就绪）：说一句无关的把它从 wait 里带出来，再重来
                await c.js("(()=>{try{window.__wbSpirit.handle('撤销上一步');return 1}catch(e){return String(e)}})()")
                await c.drain(1.0)
                await c.js("(()=>{try{window.__wbSpirit.handle('在街上盖一栋 40 米的楼');return 1}catch(e){return String(e)}})()")
                await c.drain(1.1)
                print("plan(retry):", await c.js(PLAN_GO))
            # 轮询必须紧跟点击：SwiftShader 下一张截图要 2–3 s，先截图再轮询等于跳过了整个施工段
            seen, watch_seen = [], None
            for _ in range(60):
                st = json.loads(await c.js(WATCH_STATE) or "{}")
                seen.append(st.get("state"))
                if st.get("state") == "work" and st.get("watch"):
                    watch_seen = st
                    watch_seen["mini"] = await c.js(
                        "(()=>{const m=document.getElementById('spMini');return m?(m.classList.contains('on')+'|'+m.textContent.trim()):'no-mini'})()")
                    break
                await c.drain(0.12)
            print("seen:", seen)
            print("work:", json.dumps(watch_seen, ensure_ascii=False))
            await shot("watch-plan", {"x": args.w - 400, "y": 0, "width": 400, "height": args.h})

            # ---- 3) 点「去看它干活」，验面板收起 + 站位正确 ----
            print("mini_work:", await c.js(
                "(()=>{const m=document.getElementById('spMini');return m?(m.classList.contains('on')+'|'+m.textContent.trim()):'no-mini'})()"))
            print("click:", await c.js(WATCH_CLICK))
            # 刚点完就是施工中：这一刻直渲一张（followShot 会按 SP.state 选近景档）。
            # 之前统一等 5 s 再拍，4 段 1.1 s 的施工早做完，镜头已经拉到"完工全景"档了。
            await c.drain(0.6)
            url = await c.js(
                "(()=>{try{return window.__uni3d.followShot(1120, true)}catch(e){return 'ERR:'+e.message}})()")
            if isinstance(url, str) and url.startswith("data:image"):
                import pathlib, os as _os
                p = pathlib.Path(_os.environ.get("WB_SHOT_DIR", "D:/wbshots")) / "r128b-watch-follow.png"
                p.write_bytes(base64.b64decode(url.split(",", 1)[1]))
                print("[follow-shot] ->", p)
            else:
                print("follow-shot:", str(url)[:120])
            print("fsdbg:", await c.js("(()=>{try{return JSON.stringify(window.__fsDbg||null)}catch(e){return String(e)}})()"))
            # 工地独立取图：__wbShotAt 是临时相机 + 搬天空的确定性接口（R126 起就在用），
            # 不受主相机跟拍状态/合成器滞后影响，用来证明"精灵和新楼确实在同一个工地"。
            u2 = await c.js(
                "(()=>{try{const r=window.__wbShotAt(-52,18,-46,62,760);"
                "return typeof r==='string'?r:(r&&r.url)||('OBJ:'+JSON.stringify(r).slice(0,80))}"
                "catch(e){return 'ERR:'+e.message}})()")
            if isinstance(u2, str) and u2.startswith("data:image"):
                import pathlib, os as _os
                p2 = pathlib.Path(_os.environ.get("WB_SHOT_DIR", "D:/wbshots")) / "r128b-site.png"
                p2.write_bytes(base64.b64decode(u2.split(",", 1)[1]))
                print("[site-shot] ->", p2)
            else:
                print("site-shot:", str(u2)[:140])
            await c.drain(1.2)
            print("panel_open:", await c.js(
                "(()=>{const p=document.getElementById('spiritPanel');return p?p.classList.contains('on'):'no-panel'})()"))
            print("mini:", await c.js(
                "(()=>{const m=document.getElementById('spMini');return m?(m.classList.contains('on')+'|'+m.textContent.trim()):'no-mini'})()"))
            print("dist:", await c.js(FOLLOW_CHECK))
            print("surf2:", await c.js(SURF))
            await c.send("Page.bringToFront")
            await shot("watch-follow-full")
            # 退出跟拍：按一下 W（真实按键），镜头必须还回玩家
            await c.js("""(()=>{try{
              window.dispatchEvent(new KeyboardEvent('keydown',{key:'w',bubbles:true}));
              setTimeout(()=>window.dispatchEvent(new KeyboardEvent('keyup',{key:'w',bubbles:true})),120);
              return 1}catch(e){return String(e)}})()""")
            await c.drain(1.0)
            print("follow_off:", await c.js("""(()=>{const u=window.__uni3d,sp=window.__wbSpirit;
              const s=u.surface(), c=u.camera;
              return JSON.stringify({follow:sp.follow(),
                camGap:+Math.hypot(c.position.x-s.px,c.position.z-s.pz).toFixed(1)})})()"""))

            # ---- 4) 等验收完成，再拍一张现场 ----
            for _ in range(40):
                st = json.loads(await c.js(WATCH_STATE) or "{}")
                if st.get("state") in ("done", "idle"):
                    break
                await c.drain(0.3)
            await c.drain(1.2)
            print("after:", await c.js(WATCH_STATE))
            await shot("watch-done")

            # ---- 5) 星系图旋转回归（出太空后才能开航线）----
            await c.js("(()=>{try{window.__uni3d.fly(false);window.__uni3d.exitSurface&&window.__uni3d.exitSurface();return 1}catch(e){return String(e)}})()")
            await c.drain(3.0)
            await c.js("(()=>{try{document.getElementById('btnRoute').click();return 1}catch(e){return String(e)}})()")
            await c.drain(1.8)
            print("hits:", await c.js(
                "(()=>{try{const h=window.__wbRouteHits()||[];return JSON.stringify({n:h.length,"
                "first:h[0]?h[0].t.name:null})}catch(e){return String(e)}})()"))
            print("lock:", await c.js(CLICK_HIT))
            await c.drain(1.2)
            await shot("map-rot", {"x": args.w - 348, "y": 0, "width": 348, "height": args.h})
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
