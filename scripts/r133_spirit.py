"""R132：精灵生命力（眨眼 / 嘴动 / 肘关节 / 呼吸视线 / 双层光环）取证。

验四件事：
1. 眨眼能定帧：__spPose({blink:0.08}) 后眼白压成一条缝（不是整颗头变小）
2. 说话嘴动：__spPose({mouth:0.6}) 后微笑弧纵向压扁读成"张嘴"
3. 肘关节：__spPose({bend:-0.55}) 前臂绕手肘弯，手位置随之前移
4. 施工态两圈光环都显示（SP.beam + SP.beam2），不再是一圈呼啦圈

用法：python scripts\\r132_spirit.py --port 9600
产出：D:\\wbshots\\r133-idle.png / r133-blink.png / r133-talk.png /
      r133-face.png / r133-work.png / r133-done.png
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
POSE = "(()=>{try{return JSON.stringify(window.__spPose(%s))}catch(e){return 'ERR:'+e.message}})()"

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
    ap.add_argument("--port", type=int, default=9600)
    ap.add_argument("--phase", default="all", choices=["all", "portrait", "tail", "face", "sign", "ped", "prop"])
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=800)
    # A/B 用：追加到宇宙页 URL 的查询串（如 "&abrail=0" 关摆臂渲染）
    ap.add_argument("--extra", default="")
    # 档位：high 460 行人 × 6 个 InstancedMesh，本机 SwiftShader 下 CDP 极易断；
    # 取证行人改 mid（330）能稳定拍完，形态与 high 完全同码。
    ap.add_argument("--tier", default="high")
    ap.add_argument("--gpu", action="store_true")
    args = ap.parse_args()
    globals()["QEXTRA"] = args.extra

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    # R135：本机有 Intel Iris Xe / MX450，headless 下试真 GPU（ANGLE D3D11）能显著加速；
    # SwiftShader 在 460 行人 × 6 个 InstancedMesh 时几乎每次都在进 ground 后崩。
    if args.gpu:
        glflags = ["--use-gl=angle", "--use-angle=d3d11", "--enable-gpu-rasterization", "--ignore-gpu-blocklist"]
    else:
        glflags = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    proc = subprocess.Popen([CHROME, "--headless=new"] + glflags +
                             ["--hide-scrollbars",
                             # 连跑几轮后 headless Chrome 会直接崩（CDP 无 close frame）：
                             # SwiftShader + 渲染进程的内存太紧。关 dev-shm、限渲染进程、压 V8 老生代。
                             "--disable-dev-shm-usage", "--renderer-process-limit=1",
                             "--js-flags=--max-old-space-size=512",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ('cdp-r133-' + str(int(time.time())))}",
                             f"--window-size={args.w},{args.h}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def takepic(c, js_expr, name):
        url = await c.js(js_expr)
        if isinstance(url, str) and url.startswith("data:image"):
            p = OUTDIR / f"r133-{name}.png"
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
            # 宇宙构建在本机 SwiftShader 下要 40~55 s（星球贴图 + 世界列表），且偶发整轮建不出来
            # （R132 第六/七轮就是拿 targets=[] 一路 "no-world" 假失败）。轮询 + 整页重载重试两次。
            NT = "(()=>{try{return (window.__uni3d.targets()||[]).length}catch(e){return -1}})()"
            n = 0
            for attempt in range(3):
                await c.send("Page.navigate", {"url": BASE + "/hud/universe3d.html?tier=" + args.tier + "&land=1" + (QEXTRA)})
                await c.drain(18)
                for _ in range(35):
                    n = await c.js(NT)
                    if isinstance(n, int) and n > 0:
                        break
                    await c.drain(2.0)
                print(f"targets(attempt {attempt + 1}):", n)
                if isinstance(n, int) and n > 0:
                    break

            for i in range(26):
                s = str(await c.js(SURF))
                if "ground" in s:
                    break
                # descent 是进地表的过场动画，这时候再叫 enterSurface 会被忽略（本轮就栽在这）
                if "descent" in s:
                    await c.drain(3.5)
                    continue
                print("enter:", await c.js(ENTER_SURF))
                await c.drain(3.5)
            print("surf:", await c.js(SURF))
            if "ground" not in str(await c.js(SURF)):
                # 进不去就直说，别继续拍一堆空场景把人骗了
                raise SystemExit(f"没进地表档，换端口重跑：{await c.js(SURF)}")
            await c.drain(2.5)
            print("idle:", await c.js(POS))

            PIC34 = "(()=>{try{const r=window.__wbSpiritPortrait(%s,760);return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()"
            PIC155 = "(()=>{try{const r=window.__wbSpiritPortrait(1.55,760);return typeof r==='string'?r:''}catch(e){return 'ERR:'+e.message}})()"

            # ---- 1) 待命 + 眨眼定帧 + 说话定帧 ----
            # --phase tail 时跳过：CDP 常在拍到第 4~5 张时断（Chrome 崩），
            # 所以把「人像 4 张」和「施工/完工 2 张」拆成两次跑。
            if args.phase == "sign":
                # R134：市政路牌近景。位置由页面在 buildStreetProps 时记进 surface.signAt，
                # 不再遍历场景猜 —— 那会误命中路面标线和草地块（试过两轮，全拍到草地）。
                fs = ("(()=>{try{const s=window.__uni3d.surface();"
                      "const a=(s.signAt||[]).filter(p=>p&&Math.abs(p.y)>1);"
                      "if(!a.length)return 'no-sign n0='+((s.signAt||[]).length);"
                      "window.__r134sign=a[0];"
                      "return JSON.stringify(a[0])+' n='+a.length"
                      "}catch(e){return 'ERR:'+e.message}})()")
                print("sign:", await c.js(fs))
                # 实例矩阵的平移是杆底（地表基准），牌面在 +2.24 m
                await takepic(c, "(()=>{try{const p=window.__r134sign;if(!p)return 'no-sign';"
                                   "return window.__wbShotAt(p.x,p.y+2.24,p.z,6.0,760)}catch(e){return 'ERR:'+e.message}})()",
                              "sign")
                await takepic(c, "(()=>{try{const p=window.__r134sign;if(!p)return 'no-sign';"
                                   "return window.__wbShotAt(p.x,p.y+2.00,p.z,18,760)}catch(e){return 'ERR:'+e.message}})()",
                              "street")
            elif args.phase == "ped":
                # R135：行人近景 —— 验证两条腿交替（左前右后）。
                # 行人没有独立 mesh，坐标从 __uni3d.surface().pedAt() 拿前 8 个，
                # 取离精灵最近的一个，4.5 m 平拍。
                ps = ("(()=>{try{const u=window.__uni3d;const a=u.pedAt()||[];"
                      "if(!a.length)return 'no-ped';"
                      "const s=u.surface();"
                      # 只挑「沿街直走、没在过街、没在等灯」的人 —— 过街时朝向转 90°，
                      # 侧面机位会变成正面，两条腿被躯干吃掉（一度以为是腿没生效）。
                      "const ok=a.filter(p=>!p.crossing&&p.wait<0.01);"
                      "const cand=ok.length?ok:a;let best=null,bd=1e9;"
                      "for(const p of cand){const d=Math.hypot(p.x-s.px,p.z-s.pz);"
                      "if(d<bd){bd=d;best=p}}"
                      "window.__r135ped=best;"
                      "return JSON.stringify(best)+' d='+bd.toFixed(1)+' ok='+ok.length+' n='+a.length"
                      "}catch(e){return 'ERR:'+e.message}})()")
                print("ped:", await c.js(ps))
                # 侧面平视：腿的交替只有从侧面看得见（正面被躯干遮住）
                await takepic(c, "(()=>{try{const p=window.__r135ped;if(!p)return 'no-ped';"
                                   "return window.__uni3d.pedShot(p.x,p.z,p.alongZ,5.0,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "ped")
                # 隔一小段相位再拍一张：两帧腿上位置互换才算真交替
                await c.drain(0.9)
                await takepic(c, "(()=>{try{const p=window.__r135ped;if(!p)return 'no-ped';"
                                   "return window.__uni3d.pedShot(p.x,p.z,p.alongZ,5.0,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "ped2")
                await takepic(c, "(()=>{try{const p=window.__r135ped;if(!p)return 'no-ped';"
                                   "return window.__uni3d.pedShot(p.x,p.z,p.alongZ,9.0,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "ped-far")
            elif args.phase == "prop":
                # R136：井盖 / 垃圾桶 / 消防栓近景。位置由构建期记账（surface.propAt），
                # 不从场景里搜 —— 按几何找会命中路面标线和草地块（R134 踩过两轮）。
                pp = ("(()=>{try{const a=window.__uni3d.propAt();if(!a)return 'no-prop';"
                      "window.__r136p=a;"
                      "return JSON.stringify(a).slice(0,300)"
                      "}catch(e){return 'ERR:'+e.message}})()")
                print("prop:", await c.js(pp))
                # 井盖：0.06 m 高的盘子，贴在车行道面（cityY+0.34）上。
                # 机位 2.2 m 只贴着路面看柏油；5 m 能让整块盘面进画但花纹读不出。
                # 2.9 m、目标抬 0.10 m 兼顾「盘沿落面」与「盘面纹样」。
                await takepic(c, "(()=>{try{const a=window.__r136p;if(!a||!a.man.length)return 'no-man';"
                                   "const p=a.man[0];"
                                   "return window.__wbShotAt(p.x,p.y+0.10,p.z,2.9,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "manhole")
                await takepic(c, "(()=>{try{const a=window.__r136p;if(!a||!a.bin.length)return 'no-bin';"
                                   "const p=a.bin[0];"
                                   "return window.__wbShotAt(p.x,p.y+0.55,p.z,3.2,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "bin")
                await takepic(c, "(()=>{try{const a=window.__r136p;if(!a||!a.hyd.length)return 'no-hyd';"
                                   "const p=a.hyd[0];"
                                   "return window.__wbShotAt(p.x,p.y+0.42,p.z,2.6,760)}"
                                   "catch(e){return 'ERR:'+e.message}})()",
                              "hydrant")
            elif args.phase == "face":
                # 只拍全身定帧一张：CDP 常在第 4 张崩，face 单独跑才拍得到
                print("pose-bend:", await c.js(POSE % "{blink:1,mouth:1,bend:-0.62}"))
                await takepic(c, PIC34 % "3.4", "face")
            elif args.phase != "tail":
                await takepic(c, PIC34 % "3.4", "idle")
                print("pose-open:", await c.js(POSE % "{}"))
                print("pose-blink:", await c.js(POSE % "{blink:0.08}"))
                await takepic(c, PIC155, "blink")
                print("pose-talk:", await c.js(POSE % "{blink:1,mouth:0.55,look:0.12}"))
                await c.drain(0.4)
                print("talk-state:", await c.js(POSE % "{}"))
                await takepic(c, PIC155, "talk")
                print("pose-bend:", await c.js(POSE % "{blink:1,mouth:1,bend:-0.62}"))
                await takepic(c, PIC34 % "3.4", "face")
            # 归位，别把定帧状态带进施工
            print("pose-reset:", await c.js(POSE % "{blink:null,mouth:1,bend:-0.2,look:0}"))
            await c.drain(0.6)

            # ---- 2) 盖楼，施工态拍双层光环 ----
            # --phase portrait 时跳过：本机 headless 长跑常在第 5 张前后断 CDP，
            # 把"人像 4 张"和"施工/完工 2 张"分成两次跑，避免每次都白拍。
            if args.phase != "portrait" and args.phase != "face" and args.phase != "sign" and args.phase != "ped" and args.phase != "prop":
                await c.js("(()=>{try{window.__wbSpirit.open(true);return 1}catch(e){return String(e)}})()")
                await c.drain(1.4)
                await c.js("(()=>{try{window.__wbSpirit.handle('在街上盖一栋 40 米的楼');return 1}"
                           "catch(e){return String(e)}})()")
                await c.drain(3.2)
                print("plan:", await c.js(PLAN_GO))
                seen, at_work = [], None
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
                    print("pose-work:", await c.js(POSE % "{blink:1,mouth:1}"))
                    await takepic(c, PIC34 % "4.0", "work")

                # ---- 3) 完工 ----
                for _ in range(50):
                    st = json.loads(await c.js(STATE) or "{}")
                    if st.get("st") in ("done", "idle"):
                        break
                    await c.drain(0.4)
                await c.drain(1.2)
                print("after:", await c.js(STATE))
                await takepic(c, PIC34 % "3.8", "done")
            print("exceptions:", c.events[:4])
    finally:
        proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

