"""R140：精灵执行链端到端 —— 先说打算（含选址理由）→ 确认 → 四阶段状态机 → 交结果。

原 R137 头：地表起飞 → 近地轨道 → 航线选星 → 曲速抵达 → 落到另一颗星球。

验的是用户最早点名、但一直没端到端跑过的那条链：
  1. 在地表按 Y 起飞（R124 的加力爬升 / 穿云 / 卡门线 / 近地轨道四段）
  2. 切到轨道档后读到目标列表（R127 航线面板的数据源）
  3. 锁定一颗**别的**星球 → 曲速跃迁（R129/R130）
  4. 抵达后从轨道落到那颗星球的地表（这一步才是"访问"，此前从未验过）

用法：
  & .venv\\Scripts\\python.exe scripts\\r137_launch.py --port 9900 --gpu
产出：
  D:\\wbshots\\r137-launch.png  （爬升途中，天空已转暗）
  D:\\wbshots\\r137-warp.png   （曲速场里）
  D:\\wbshots\\r137-arrive.png （抵达环绕，目标星与船同框）
  D:\\wbshots\\r137-land.png   （另一颗星球的地表）

已知陷阱（历史）：
- headless SwiftShader 进 ground 后 1~3 s 必断 CDP，必须 --gpu；
- Page.captureScreenshot 对 WebGL 有几帧滞后，所以每张前先 drain 一会儿；
- 起飞这 6 秒是 setInterval 状态机，与帧率解耦，别用 rAF 假设判断进度。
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


SURF = ("(()=>{try{const s=window.__uni3d.surface();"
        "return JSON.stringify({mode:s.mode,active:!!s.active,alt:Math.round(s.alt||0),"
        "px:Math.round(s.px||0),pz:Math.round(s.pz||0),pt:s.planetTier,b:(s.buildings||[]).length})}"
        "catch(e){return 'ERR:'+e.message}})()")

NT = "(()=>{try{return (window.__uni3d.targets()||[]).length}catch(e){return -1}})()"

ENTER_SURF = """(()=>{try{
  const u=window.__uni3d, s=u.surface();
  if(s.active) return 'already';
  const ts=(u.targets()||[]).filter(t=>t.kind==='world'&&t.planetKind!=='gas');
  if(!ts.length) return 'no-world';
  const t=ts[0]; u.enterSurface(t); return 'enter:'+t.name;
}catch(e){return String(e)}})()"""

PRESS_Y = """(()=>{try{
  const mk=()=>new KeyboardEvent('keydown',{code:'KeyY',key:'y',bubbles:true});
  window.dispatchEvent(mk()); document.dispatchEvent(mk());
  return 'sent';
}catch(e){return String(e)}})()"""

# 太空档选一颗「不是当前这颗」的岩石行星，留引用给后面 lock / enterSurface。
# R137/R139 各踩一次的坑：按 ship 到目标的距离猜"哪颗是自己脚下这颗"不可靠
# （船起始位置离自己星球中心 410 单位，而 r 只有 21），两次都白跃迁回了我的星球。
# 现在直接用页面给的 planetInfo().id 比对；并优先挑 desert（= 火星）以便同时验建筑分档。
PICK = """(()=>{try{
  const u=window.__uni3d, a=u.targets()||[], sh=u.ship;
  const pi=(u.planetInfo?u.planetInfo():{})||{};
  const ws=a.filter(t=>t.kind==='world'&&t.planetKind!=='gas'&&t.id!==pi.id);
  const pref=ws.filter(t=>t.planetKind==='desert');
  const pick=pref.length?pref:ws;
  window.__r137ts=pick;
  return JSON.stringify({here:pi, all:ws.length+1, far:ws.length, desert:pref.length,
    list:pick.slice(0,5).map(t=>({id:t.id,name:t.name,kind:t.planetKind,km:t.radiusKm,
      d:Math.round(Math.hypot(sh.x-t.x,sh.z-t.z))}))});
}catch(e){return 'ERR:'+e.message}})()"""


# 状态 + 聊天气泡最近的文本：SP.log 存的是 {t:时间戳,...}，直接读 log 看不到阶段名，
# 四阶段（选址/材料/施工/验收）是 addLine() 写进 #spiritFeed 的，所以取证读 DOM 文本。
SP_STATE = ("(()=>{try{const s=window.__wbSpirit;if(!s)return 'no-spirit';"
            "const f=document.getElementById('spiritFeed');"
            "return JSON.stringify({st:s.state(),blds:s.blds().length,"
            "stg:(s.stages?s.stages().slice(-8).map(x=>x.text):[]),"
            "feed:f?f.innerText.replace(/\\s+/g,' ').slice(-600):''})}"
            "catch(e){return 'ERR:'+e.message}})()")
def mk_handle(say):
    """R142：句子可由 --say 传入，便于用同一套流程验收解析/归属改动。"""
    return ("(()=>{try{const r=window.__wbSpirit.handle(%s);"
            "return JSON.stringify(r)}catch(e){return 'ERR:'+e.message}})()" % json.dumps(say, ensure_ascii=True))


HANDLE = mk_handle("在这条街边建一栋三层小楼")
PENDING = ("(()=>{try{const s=window.__wbSpirit;return s?String(!!s.pending):'no-spirit'}catch(e){return 'ERR:'+e.message}})()")
CLICK_OK = ("(()=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.trim()==='\\u5c31\\u8fd9\\u4e48\\u505a');"
            "if(!b)return 'no-btn';b.click();return 'clicked'})()")
OPEN = "(()=>{try{window.__wbSpirit.open();return 'opened'}catch(e){return 'ERR:'+e.message}})()"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9910)
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    ap.add_argument("--tier", default="high")
    ap.add_argument("--say", default=None, help="R142：要用哪句话让精灵干活（默认三层小楼）")
    args = ap.parse_args()
    handle_js = mk_handle(args.say) if args.say else HANDLE

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    glflags = ["--use-gl=angle", "--use-angle=d3d11", "--enable-gpu-rasterization", "--ignore-gpu-blocklist"]
    proc = subprocess.Popen([CHROME, "--headless=new"] + glflags +
                            ["--hide-scrollbars",
                             "--disable-dev-shm-usage", "--renderer-process-limit=1",
                             "--js-flags=--max-old-space-size=512",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r140-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def snap(c, name):
        r = await c.send("Page.captureScreenshot", {"format": "png"})
        b = r.get("result", {}).get("data")
        if not b:
            print(f"[{name}] 截屏失败")
            return None
        p = OUTDIR / f"r140-{name}.png"
        p.write_bytes(base64.b64decode(b))
        print(f"[{name}] -> {p}")
        return p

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
        async with websockets.connect(ws_url, max_size=None,
                                      ping_interval=None, ping_timeout=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.js(f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'")

            n = 0
            for attempt in range(3):
                # R142：带 cache-buster —— 同一个 URL 反复跑时 headless 会拿磁盘缓存里的旧 html，
                # 改完材质再跑常看到"没生效"（本轮踩了一次）。
                await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=" + args.tier + "&land=1&_=" + str(int(time.time()))})
                await c.drain(18)
                for _ in range(35):
                    n = await c.js(NT)
                    if isinstance(n, int) and n > 0:
                        break
                    await c.drain(2.0)
                print(f"targets(attempt {attempt + 1}):", n)
                if isinstance(n, int) and n > 0:
                    break
            if not isinstance(n, int) or n <= 0:
                raise SystemExit("轨道没建起来，换端口重跑")

            for i in range(26):
                s = str(await c.js(SURF))
                if "ground" in s:
                    break
                if "descent" in s:
                    await c.drain(3.5)
                    continue
                print("enter:", await c.js(ENTER_SURF))
                await c.drain(3.5)
            s0 = str(await c.js(SURF))
            print("surf(ground):", s0)
            if "ground" not in s0:
                raise SystemExit(f"没进地表档：{s0}")
            await c.drain(2.5)

            # ---- 1) 精灵：先说打算（对话输入一句，应回预演卡 + 选址理由） ----
            print("open:", await c.js(OPEN))
            await c.drain(1.2)
            print("state0:", await c.js(SP_STATE))
            print("handle:", await c.js(handle_js))
            await c.drain(2.2)
            print("pending:", await c.js(PENDING))
            print("state1:", await c.js(SP_STATE))
            await snap(c, "pre")

            # ---- 2) 确认 → 四阶段状态机（选址/材料/施工/验收） ----
            print("click:", await c.js(CLICK_OK))
            # R144：确认后立刻读一次迷你胶囊（此时必然在 work/选址阶段），
            # 循环里那几次都太晚 —— 读完时已经走到下一段甚至 done，等于测不到 work 态。
            await c.drain(0.5)
            print("mini@t0:", await c.js("(()=>{const m=document.getElementById('spMini');const d=document.getElementById('spMiniDots');"
                                        "return JSON.stringify({on:!!(m&&m.classList.contains('on')),st:(window.__wbSpirit.state()||{}),"
                                        "stage:(document.getElementById('spMiniStage')||{}).textContent,dots:d?d.children.length:0,"
                                        "disp:m?getComputedStyle(m).display:null})})()"))
            STAGES = ["选址", "材料", "施工", "验收"]
            seen = []
            for i in range(44):
                await c.drain(1.3)
                st = str(await c.js(SP_STATE))
                print(f"t{i}:", st)
                try:
                    j = json.loads(st)
                except Exception:
                    continue
                feed = j.get("feed") or ""
                # 四阶段在 state 上都是 'work'，只能按气泡里出现的阶段名去重
                for name in STAGES:
                    if name in feed and name not in seen:
                        seen.append(name)
                        await snap(c, "stage-%d-%s" % (len(seen), name))
                        # R144：施工阶段收起面板，验证迷你胶囊自带的段位点（此时步骤条看不见）
                        if name == "选址":
                            try:
                                print("close@work:", await c.js("(()=>{const b=document.getElementById('spClose');if(!b)return 'no-btn';b.click();return 'closed'})()"))
                                # R144：只等 120 ms —— 等 900 ms 时阶段已经走到验收，胶囊显示的是"结果已交"，
                                # 等于什么也没验到（本轮踩过）。work 每段只驻留 1.4 s。
                                await c.drain(0.12)
                                print("mini@work:", await c.js("(()=>{const m=document.getElementById('spMini');const d=document.getElementById('spMiniDots');"
                                                              "return JSON.stringify({on:!!(m&&m.classList.contains('on')),st:(window.__wbSpirit.state()||{}).st,"
                                                              "stage:(document.getElementById('spMiniStage')||{}).textContent,dots:d?d.children.length:0,"
                                                              "disp:m?getComputedStyle(m).display:null})})()"))
                                await snap(c, "mini-work")
                                print("reopen:", await c.js("(()=>{const b=document.getElementById('spMini');if(!b)return 'no-btn';b.click();return 'reopened'})()"))
                                await c.drain(0.4)
                            except Exception as e:
                                print("mini@work err", e)
                if j.get("st") in ("done", "idle") and j.get("blds", 0) > 0 and len(seen) >= 3:
                    break
            print("states seen:", seen, "four_stage_ok:", len(seen) >= 4)
            # R144：紧贴 done 抓一次迷你胶囊状态（1.6 s 后就回 idle 收起了）
            try:
                print("mini@done:", await c.js("(()=>{const m=document.getElementById('spMini');const d=document.getElementById('spMiniDots');return JSON.stringify({on:!!(m&&m.classList.contains('on')),txt:(document.getElementById('spMiniTxt')||{}).textContent,dots:d?d.children.length:0})})()"))
            except Exception as e:
                print("mini@done err", e)
            await c.drain(1.6)
            await snap(c, "done")
            print("final:", await c.js(SP_STATE))
            # R142：结果帧之外再拍一张精灵机位的近景 —— 立面贴图/尺寸比例只有近看才能判。
            print("pbr:", await c.js("(()=>({kit: !!window.PBRKit, fac: !!(window.PBRKit&&window.PBRKit.facade), vars: (window.PBR_FAC_VARS||[]).length}))()"))
            print("blds:", await c.js("(()=>{try{return JSON.stringify(window.__wbSpirit.blds())}catch(e){return 'ERR:'+e.message}})()"))
            print("mats:", await c.js("(()=>{try{return JSON.stringify(window.__wbSpirit.mats())}catch(e){return 'ERR:'+e.message}})()"))
            # R142：楼立面近景（__wbShotAt 直渲 dataURL）—— 判定"外墙到底有没有窗"的唯一证据。
            try:
                du = await c.js("(()=>{try{const b=window.__wbSpirit.blds();if(!b.length)return null;"
                                "const o=b[b.length-1];return window.__wbShotAt(o.x,o.h*0.55,o.z,Math.max(52,o.w*2.2),900)}catch(e){return 'ERR:'+e.message}})()")
                if isinstance(du, str) and du.startswith("data:image"):
                    raw = base64.b64decode(du.split(",", 1)[1])
                    (OUTDIR / "r140-bld-near.jpg").write_bytes(raw)
                    print("[bld-near] ->", OUTDIR / "r140-bld-near.jpg", len(raw), "bytes")
                else:
                    print("bld-near:", du)
            except Exception as e:
                print("bld-near err", e)
            try:
                fs = await c.js("(()=>{try{const s=window.__uni3d.followShot();return s?'ok':String(s)}catch(e){return 'ERR:'+e.message}})()")
                print("followShot:", fs)
            except Exception as e:
                print("followShot err", e)
            await c.drain(2.5)
            await snap(c, "done-near")
            print("exceptions:", c.events[:6])
            print("RESULT", "FLOW-OK" if len(seen) >= 4 else "FLOW-PARTIAL")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
