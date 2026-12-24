"""R95 场景真实化：把 universe3d 各档截图并记录报错（用于人眼判定"像不像真的"）。

用法：python scripts\\r95_shot.py --port 9401
产出：D:\\tmp-wb\\shot95-<档>.png + 控制台输出每档的 JS 异常 / console error / 4xx5xx
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import subprocess
import sys
import time
import urllib.request
import os
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUTDIR = Path(os.environ.get("WB_SHOT_DIR") or r"D:\tmp-wb")

SHOTS = [
    ("globe", "/hud/universe3d.html", 16),
    ("street", "/hud/universe3d.html?drive=1&land=1&pause=1&noauto=1", 30),
    ("cockpit", "/hud/universe3d.html?drive=1&land=1&cam=1&pause=1&noauto=1", 30),
    ("fly", "/hud/universe3d.html?fly=1&land=1&pause=1&noauto=1", 30),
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
            self._ev(m)

    def _ev(self, m):
        method = m.get("method")
        p = m.get("params", {})
        if method == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            self.events.append(("exception", (d.get("exception") or {}).get("description") or d.get("text") or "?"))
        elif method == "Runtime.consoleAPICalled":
            if p.get("type") in ("error", "warning"):
                self.events.append(("console." + p["type"],
                                    " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]))
        elif method == "Network.responseReceived":
            r = p["response"]
            if r.get("status", 0) >= 400:
                self.events.append(("http." + str(r["status"]), r.get("url", "")[:160]))
        elif method == "Network.loadingFailed":
            self.events.append(("netfail", (p.get("errorText") or "") + " " + (p.get("type") or "")))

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
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9401)
    ap.add_argument("--only", default="")
    ap.add_argument("--tier", default="high", help="low/mid/high/auto（截图锁档，默认 high）")
    ap.add_argument("--w", type=int, default=1600)
    ap.add_argument("--h", type=int, default=900)
    args = ap.parse_args()
    shots = SHOTS
    if args.only:
        want = {s.strip() for s in args.only.split(",")}
        shots = [s for s in SHOTS if s[0] in want]

    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--use-gl=angle", "--use-angle=swiftshader",
                             "--enable-unsafe-swiftshader", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir={OUTDIR / ("cdp-r95-" + str(int(time.time())))}",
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
            for m in ("Page.enable", "Runtime.enable", "Network.enable", "Log.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": args.w, "height": args.h, "deviceScaleFactor": 1, "mobile": False})
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'", "returnByValue": True})
            for name, path, wait in shots:
                # R104：档位必须在进场前从 URL 锁定（enterSurface 对已进入地表直接 return，
                # 运行期 setSurfaceTier 只改一个不会被读的变量，一直截到的是 low 档）。
                if args.tier and args.tier != "auto":
                    path = path + ("&" if "?" in path else "?") + "tier=" + args.tier
                c.events = []
                await c.send("Page.navigate", {"url": BASE + path})
                await c.drain(min(wait, 12))
                # 截图必须锁高档：软件渲染下自适应会降到 low（无阴影、130 栋楼、256 贴图），
                # 那样截出来的是"降载后"的画面，判不了材质做得好不好。
                await c.send("Runtime.evaluate", {"expression":
                            f"(()=>{{try{{window.__uni3d&&window.__uni3d.setSurfaceTier('{args.tier}');return 'ok';}}catch(e){{return String(e);}}}})()",
                            "returnByValue": True})
                await c.drain(max(0, wait - 12))
                # 把渲染统计也读回来：drawcall / 三角面 / 纹理数，确认材质真的换上了
                st = await c.send("Runtime.evaluate", {"expression": "JSON.stringify(window.__wbStats ? window.__wbStats() : {})", "returnByValue": True})
                shot = await c.send("Page.captureScreenshot", {"format": "png"})
                out = OUTDIR / f"shot95-{name}.png"
                out.write_bytes(base64.b64decode(shot["result"]["data"]))
                evs = c.events
                report[name] = {
                    "shot": str(out),
                    "stats": st.get("result", {}).get("result", {}).get("value"),
                    "exceptions": [e for t, e in evs if t == "exception"][:5],
                    "console_errors": [e for t, e in evs if t == "console.error"][:5],
                    "http_errors": sorted({e for t, e in evs if t.startswith("http.")})[:8],
                    "netfail": [e for t, e in evs if t == "netfail"][:5],
                }
                print(f"[{name}] -> {out}")
                for k in ("exceptions", "console_errors", "http_errors", "netfail"):
                    if report[name][k]:
                        print(f"   {k}: {report[name][k]}")
                print(f"   stats: {report[name]['stats']}")
    finally:
        proc.kill()
    (OUTDIR / "shot95-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
