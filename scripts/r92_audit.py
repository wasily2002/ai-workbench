"""R92：HUD 页面级可商用自检（桌面 1440x900 / 手机 390x844 各跑一遍）。

之前 92 轮里，"页面有没有问题"一直靠人肉点开看一眼；能自动化验证的只有后端
pytest。于是本轮把**前端外壳**也变成了可回归的数字：

* JS 异常 / console error  —— 页面脚本在真实浏览器里有没有抛
* 失败请求（4xx/5xx）      —— 面板数据接口有没有 500（R92 就是这么抓到
                              `/api/revrelay/stats` → no such table 的）
* 横向溢出                 —— 手机 390px 下整页被内容撑宽（表格 / nowrap 徽标）
* 首屏文本量               —— 白屏/渲染失败的下限检查

用法（需要服务已在 8010 运行，账号 r89demo 可用）：
    python scripts\\r92_audit.py                # 打全部页面
    python scripts\\r92_audit.py --port 9362    # 换 CDP 端口
    python scripts\\r92_audit.py --only index,copilot

退出码：有 error 级问题（异常 / console error / 5xx / 真实横向溢出）→ 1。
注意：`transform` 移出屏幕的抽屉面板与 `html{overflow:hidden}` 的全屏页不算溢出
（用户看不到也滚不到），只作为 `clipped` 记录——这条口径是 R92 现场踩出来的。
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
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8010"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eval" / "results" / "r92-audit.json"

PAGES = [
    ("index", "驾驶舱"), ("universe", "星图"), ("universe3d", "星图 3D"),
    ("world", "我的星球"), ("world3d", "星球 3D"), ("planet", "行星"),
    ("market", "书店"), ("files", "文件"), ("group", "群聊"),
    ("copilot", "副驾"), ("indoor", "室内"), ("micro", "微观"),
    ("entity", "意识体"), ("evolve", "进化"), ("plugins", "插件"),
    ("control", "控制台"), ("pay", "计费"),
]
VIEWPORTS = [("desktop", 1440, 900, 1.0), ("mobile", 390, 844, 2.0)]
SLOW = {"universe3d": 6.0}   # 3D 首帧要等贴图/实例化

MEASURE = r"""(() => {
  const de = document.documentElement;
  const vw = window.innerWidth;
  const htmlOv = getComputedStyle(de).overflowX;
  const bodyOv = document.body ? getComputedStyle(document.body).overflowX : 'visible';
  // html 或 body 任一 overflow:hidden，溢出就被裁掉：用户既看不到也滚不到（群聊/行星是这种全屏页）
  const clipped = htmlOv === 'hidden' || bodyOv === 'hidden';
  const over = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    if (cs.transform && cs.transform !== 'none') continue;   // 抽屉/滑入面板：移出屏幕是设计
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    if (r.right > vw + 2) {
      over.push({tag: el.tagName.toLowerCase(), id: el.id || '',
                 cls: (el.className || '').toString().slice(0, 40),
                 right: Math.round(r.right)});
      if (over.length >= 6) break;
    }
  }
  const txt = (document.body ? document.body.innerText : '').trim();
  return JSON.stringify({
    title: document.title,
    scrollW: de.scrollWidth, clientW: de.clientWidth, vw: vw,
    overflow: de.scrollWidth - de.clientWidth,
    clipped: clipped,
    over: over,
    textLen: txt.length,
    head: txt.slice(0, 80).replace(/\s+/g, ' ')
  });
})()"""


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
            self.events.append(("exception", (d.get("exception") or {}).get("description")
                                or d.get("text") or "?"))
        elif method == "Runtime.consoleAPICalled":
            if p.get("type") in ("error", "warning"):
                self.events.append(("console." + p["type"],
                                    " ".join(str(a.get("value", a.get("description", "")))
                                             for a in p.get("args", []))[:300]))
        elif method == "Log.entryAdded":
            e = p["entry"]
            if e.get("level") in ("error", "warning"):
                self.events.append(("log." + e["level"],
                                    (e.get("url") or "")[:80] + " " + (e.get("text") or "")[:200]))
        elif method == "Network.responseReceived":
            r = p["response"]
            if r.get("status", 0) >= 400:
                self.events.append(("http." + str(r["status"]), r.get("url", "")[:140]))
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


def judge(rec: dict) -> list[str]:
    """把一条记录判成问题清单（口径写在一处，报告与退出码都用它）。"""
    bad = []
    m = rec["metrics"]
    if rec["exceptions"]:
        bad.append("js-exception")
    if rec["console_errors"]:
        bad.append("console-error")
    if any(h.startswith("5") or h.startswith("4") for h in rec["http_errors"]):
        bad.append("http-4xx5xx")
    if m.get("overflow", 0) > 2 and not m.get("clipped"):
        bad.append(f"overflow:{m['overflow']}px")
    if m.get("textLen", 0) < 60 and rec["page"] not in ("world3d", "universe3d"):
        bad.append("blank-ish")
    return bad


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9360)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    pages = PAGES
    if args.only:
        want = {s.strip() for s in args.only.split(",")}
        pages = [p for p in PAGES if p[0] in want]

    tok = api("POST", "/api/auth/login",
              {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir=D:\\tmp-wb\\cdp-r92-{int(time.time())}",
                             "--window-size=1440,900", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        ws_url = None
        for _ in range(80):
            try:
                for t in json.load(urllib.request.urlopen(
                        f"http://127.0.0.1:{args.port}/json/list", timeout=2)):
                    if t.get("type") == "page":
                        ws_url = t["webSocketDebuggerUrl"]
                if ws_url:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if not ws_url:
            print("chrome CDP 没起来"); return 2
        async with websockets.connect(ws_url, max_size=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
                await c.send(m)
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.2)
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'",
                        "returnByValue": True})
            for vname, w, h, dsf in VIEWPORTS:
                await c.send("Emulation.setDeviceMetricsOverride",
                             {"width": w, "height": h, "deviceScaleFactor": dsf,
                              "mobile": vname == "mobile"})
                for page, label in pages:
                    c.events = []
                    await c.send("Page.navigate", {"url": f"{BASE}/hud/{page}.html"})
                    await c.drain(SLOW.get(page, 3.5))
                    r = await c.send("Runtime.evaluate", {"expression": MEASURE,
                                                          "returnByValue": True})
                    val = r.get("result", {}).get("result", {}).get("value")
                    evs = c.events
                    rec = {
                        "page": page, "label": label, "viewport": vname,
                        "exceptions": [e for t, e in evs if t == "exception"][:4],
                        "console_errors": [e for t, e in evs if t == "console.error"][:4],
                        "http_errors": sorted({e for t, e in evs if t.startswith("http.")})[:6],
                        "metrics": json.loads(val) if val else {},
                    }
                    rec["issues"] = judge(rec)
                    results.append(rec)
                    print(f"{vname:7s} {page:11s} {'OK' if not rec['issues'] else ' '.join(rec['issues'])}")
                    if vname == "desktop" and page in ("index", "copilot"):
                        shot = await c.send("Page.captureScreenshot", {"format": "png"})
                        Path(rf"D:\tmp-wb\r92-{page}.png").write_bytes(
                            base64.b64decode(shot["result"]["data"]))
    finally:
        proc.kill()

    summary = {
        "pages": len(pages), "viewports": [v[0] for v in VIEWPORTS],
        "checks": len(results),
        "ok": sum(1 for r in results if not r["issues"]),
        "bad": [{"page": r["page"], "viewport": r["viewport"], "issues": r["issues"]}
                for r in results if r["issues"]],
        "results": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{summary['ok']}/{summary['checks']} 干净 · {len(summary['bad'])} 处问题 → {OUT}")
    return 0 if not summary["bad"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
