"""R93：把 R92 的「页面能不能加载」推进到「点一下会不会坏 / 断网 / 登录过期」。

R92 的审计只看三件事：脚本抛没抛、接口有没有 4xx/5xx、手机有没有被撑宽。它证明的
是"打开就崩"这一档已经没有了，证明不了下面这三件更常见的事故：

| 场景 | 真实现象 | 本脚本怎么测 |
|---|---|---|
| 点一下 | 按钮点下去 500 / 无反应 / 抛异常 | 用**真实鼠标事件**点第一个可见控件，比较点完的 DOM 与网络 |
| 断网 | 页面白屏、无限转圈、栈溢出 | CDP 断网后重载，要求"仍有正文 + 无异常" |
| 登录态过期 | 401 连环弹窗、界面看着像正常但全是 0 | 写入坏 token 后重载，要求"能回到登录/提示" |

外加视口从 2 档扩到 4 档（1440 / 768 / 390 / 320）——768 是平板横竖共存的分界，
320 是 iPhone SE 一代的宽度，是"最窄的真机"。

用法（服务需已跑在 8010）：
    python scripts\\r93_audit.py                  # 全量：4 视口 × 17 页 + 3 类交互
    python scripts\\r93_audit.py --only-load      # 只跑加载审计（相当于 R92 的扩展版）
    python scripts\\r93_audit.py --port 9370
退出码：任一 error 级问题 → 1。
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r92_audit import BASE, CHROME, MEASURE, PAGES, ROOT, SLOW, CDP, api, judge  # noqa: E402

OUT = ROOT / "eval" / "results" / "r93-audit.json"

VIEWPORTS = [
    ("desktop", 1440, 900, 1.0),
    ("tablet", 768, 1024, 2.0),
    ("mobile", 390, 844, 2.0),
    ("small", 320, 568, 2.0),
]

# 交互场景：只点"安全控件"。删除/退出/支付这类会改数据的按钮一律不碰——
# 自检脚本不该成为事故来源。
TAP_PAGES = ["index", "files", "evolve", "control", "market", "entity"]
DANGER = ("删除", "退出", "清空", "重置", "支付", "下单", "解绑", "注销", "停止", "撤销")

PICK = """(() => {
  const DANGER = %s;
  const vw = window.innerWidth, vh = window.innerHeight;
  // 控件优先于链接：点链接大多只是"换页"，测不到本页逻辑；按钮/页签才有交互态。
  // 注意必须分两趟查——querySelectorAll 按**文档顺序**返回，写在一个选择器里
  // 导航栏的 <a> 永远排在页面按钮前面（R93 第二次误报就是这么来的）。
  const CTRL = 'button, [role=button], [data-tab], .tab, input[type=checkbox]';
  const LINK = 'a[href]';
  function probe(el) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.pointerEvents === 'none') return null;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return null;
    const r = el.getBoundingClientRect();
    if (r.width < 12 || r.height < 12) return null;
    // 必须在视口内且不被别的层盖住，否则"点了没反应"测的是遮挡不是逻辑
    if (r.top < 0 || r.left < 0 || r.bottom > vh || r.right > vw) return null;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(cx, cy);
    if (!top || !(el === top || el.contains(top) || top.contains(el))) return null;
    const label = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 30);
    if (DANGER.some(d => label.includes(d))) return null;
    // 指向当前页的链接点了当然"没反应"——那是设计，不是 bug（R93 首轮就误报过导航品牌位）
    const href = el.getAttribute('href') || '';
    if (href && el.tagName === 'A') {
      try {
        const u = new URL(href, location.href);
        if (u.pathname === location.pathname && u.search === location.search) return null;
      } catch (_) {}
    }
    return {cx: Math.round(cx), cy: Math.round(cy), label: label,
            tag: el.tagName.toLowerCase(), href: href};
  }
  // 页头导航里的链接一律不当目标：它们只负责换页，点了必然"有反应"，等于白测一条
  const inNav = (el) => !!(el.closest('#hudNav, nav, header'));
  for (const el of document.querySelectorAll(CTRL)) {
    const hit = probe(el);
    if (hit) return JSON.stringify(hit);
  }
  for (const el of document.querySelectorAll(LINK)) {
    if (inNav(el)) continue;
    const hit = probe(el);
    if (hit) return JSON.stringify(hit);
  }
  return 'null';
})()"""

SNAP = """(() => {
  const b = document.body ? document.body.innerText.trim() : '';
  return JSON.stringify({len: b.length, head: b.slice(0, 60).replace(/\\s+/g, ' '),
                         modals: document.querySelectorAll('.modal,.drawer,.open,[aria-modal=true]').length,
                         htmlLen: document.body ? document.body.innerHTML.length : 0,
                         pressed: document.querySelectorAll('[aria-pressed=true],.active,.on,.sel').length,
                         checks: document.querySelectorAll('input:checked').length,
                         sig: (() => { let h = 0; for (const ch of b) h = (h * 31 + ch.charCodeAt(0)) | 0; return h; })()});
})()"""


async def load_page(c: CDP, page: str, wait: float) -> dict:
    c.events = []
    await c.send("Page.navigate", {"url": f"{BASE}/hud/{page}.html"})
    await c.drain(wait)
    r = await c.send("Runtime.evaluate", {"expression": MEASURE, "returnByValue": True})
    val = r.get("result", {}).get("result", {}).get("value")
    evs = c.events
    rec = {
        "page": page, "kind": "load",
        "exceptions": [e for t, e in evs if t == "exception"][:4],
        "console_errors": [e for t, e in evs if t == "console.error"][:4],
        "http_errors": sorted({e for t, e in evs if t.startswith("http.")})[:6],
        "metrics": json.loads(val) if val else {},
    }
    rec["issues"] = judge(rec)
    return rec


async def tap_roundtrip(c: CDP, page: str, wait: float) -> dict:
    """真实鼠标点一下：按下+抬起，然后看有没有异常/失败请求，以及界面有没有变化。"""
    c.events = []
    await c.send("Page.navigate", {"url": f"{BASE}/hud/{page}.html"})
    await c.drain(wait)
    before = await c.send("Runtime.evaluate", {"expression": SNAP, "returnByValue": True})
    b = json.loads(before["result"]["result"]["value"] or "{}")
    pick = await c.send("Runtime.evaluate", {"expression": PICK % json.dumps(list(DANGER)),
                                            "returnByValue": True})
    raw = pick["result"]["result"].get("value")
    target = json.loads(raw) if raw and raw != "null" else None
    rec = {"page": page, "kind": "tap", "target": target,
           "exceptions": [], "console_errors": [], "http_errors": [], "issues": []}
    if not target:
        # 画布页（星球/微观）整屏没有 DOM 控件，属于设计；记 skipped，不当故障
        rec["skipped"] = "no-clickable"
        return rec
    c.events = []          # 只统计点击之后发生的事
    for t in ("mousePressed", "mouseReleased"):
        await c.send("Input.dispatchMouseEvent",
                     {"type": t, "x": target["cx"], "y": target["cy"],
                      "button": "left", "clickCount": 1})
    await c.drain(2.0)
    after = await c.send("Runtime.evaluate", {"expression": SNAP, "returnByValue": True})
    a = json.loads(after["result"]["result"]["value"] or "{}")
    evs = c.events
    rec["exceptions"] = [e for t, e in evs if t == "exception"][:4]
    rec["console_errors"] = [e for t, e in evs if t == "console.error"][:4]
    rec["http_errors"] = sorted({e for t, e in evs if t.startswith("http.")})[:6]
    navigated = await c.send("Runtime.evaluate",
                             {"expression": "location.pathname + '|' + location.search",
                              "returnByValue": True})
    rec["url_after"] = navigated["result"]["result"].get("value")
    rec["changed"] = {"text": a.get("sig") != b.get("sig"),
                      "modal": a.get("modals", 0) != b.get("modals", 0),
                      "dom": a.get("htmlLen", 0) != b.get("htmlLen", 0),
                      "state": (a.get("pressed", 0) != b.get("pressed", 0)
                                or a.get("checks", 0) != b.get("checks", 0)),
                      "url": "/hud/" + page + ".html" not in (rec["url_after"] or "")}
    if rec["exceptions"]:
        rec["issues"].append("js-exception")
    if rec["console_errors"]:
        rec["issues"].append("console-error")
    if any(h[:1] in "45" for h in rec["http_errors"]):
        rec["issues"].append("http-4xx5xx")
    if not any(rec["changed"].values()):
        # 点下去 DOM 没变化只记警告，不判故障：files 的"打开"要先填路径、entity 的下拉
        # 是原生弹层、暂停自动刷新只换一个字（长度不变）。这类"幂等 / 需前置输入"的控件
        # 大量存在，判成故障会把真故障淹掉。真正判故障的是异常与 4xx/5xx。
        rec["warnings"] = ["no-effect"]
    return rec


async def offline(c: CDP, page: str, wait: float) -> dict:
    """断网后重载：不要求功能可用，要求**不白屏、不抛异常**，并且能看出「连不上」。"""
    c.events = []
    await c.send("Network.emulateNetworkConditions",
                 {"offline": True, "latency": 0, "downloadThroughput": 0, "uploadThroughput": 0})
    try:
        await c.send("Page.navigate", {"url": f"{BASE}/hud/{page}.html"})
        await c.drain(wait)
        r = await c.send("Runtime.evaluate", {"expression": MEASURE, "returnByValue": True})
        val = r.get("result", {}).get("result", {}).get("value")
        txt = ""
        r2 = await c.send("Runtime.evaluate", {"expression":
                          "document.body ? document.body.innerText : ''", "returnByValue": True})
        txt = (r2["result"]["result"].get("value") or "")
        evs = c.events
    finally:
        await c.send("Network.emulateNetworkConditions",
                     {"offline": False, "latency": 0, "downloadThroughput": -1,
                      "uploadThroughput": -1})
    rec = {"page": page, "kind": "offline",
           "exceptions": [e for t, e in evs if t == "exception"][:4],
           "console_errors": [e for t, e in evs if t == "console.error"][:4],
           "http_errors": sorted({e for t, e in evs if t.startswith("http.")})[:6],
           "metrics": json.loads(val) if val else {}}
    rec["issues"] = []
    if rec["exceptions"]:
        rec["issues"].append("js-exception")
    m = rec["metrics"]
    # 离线时的正确行为有两种：显示缓存的页面正文，或至少给出"连不上"的字样。
    # 白屏（textLen 个位数）才是 bug。
    if m.get("textLen", 0) < 20:
        rec["issues"].append("offline-blank")
    rec["hint_visible"] = any(k in txt for k in ("离线", "连不上", "网络", "重试", "失败"))
    return rec


async def expired(c: CDP, page: str, wait: float) -> dict:
    """登录态过期（坏 token）：不许连环 500，要么回登录页、要么界面明说没登录。"""
    c.events = []
    await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
    await c.drain(0.8)
    await c.send("Runtime.evaluate", {"expression":
                "localStorage.setItem('wb_token', 'expired-token-r93'); 'ok'", "returnByValue": True})
    await c.send("Page.navigate", {"url": f"{BASE}/hud/{page}.html"})
    await c.drain(wait)
    r2 = await c.send("Runtime.evaluate", {"expression":
                      "document.body ? document.body.innerText : ''", "returnByValue": True})
    txt = r2["result"]["result"].get("value") or ""
    evs = c.events
    rec = {"page": page, "kind": "expired",
           "exceptions": [e for t, e in evs if t == "exception"][:4],
           "console_errors": [e for t, e in evs if t == "console.error"][:4],
           "http_errors": sorted({e for t, e in evs if t.startswith("http.")})[:6],
           "textLen": len(txt.strip())}
    rec["issues"] = []
    if rec["exceptions"]:
        rec["issues"].append("js-exception")
    # 401 是**预期**的（凭证过期），不算问题；5xx 才是。
    if any(h.startswith("5") for h in rec["http_errors"]):
        rec["issues"].append("http-5xx")
    rec["login_hint"] = any(k in txt for k in ("登录", "登录已过期", "重新登录", "未登录"))
    if rec["textLen"] < 20:
        rec["issues"].append("expired-blank")
    elif not rec["login_hint"]:
        rec["issues"].append("expired-silent")   # 界面看着正常、其实全是空数据
    return rec


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9370)
    ap.add_argument("--only-load", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--skip-shots", action="store_true")
    # 分片：全量一轮约 6 分钟，控制台/工具的单次上限 5 分钟会把进程连服务一起收掉。
    # 所以默认允许分两次跑，第二次 --merge 把结果合进同一个 json。
    ap.add_argument("--viewports", default="", help="desktop,tablet,mobile,small 的子集")
    ap.add_argument("--merge", action="store_true", help="与已有 OUT 合并（按 page+kind+viewport 去重）")
    args = ap.parse_args()

    viewports = VIEWPORTS
    if args.viewports:
        want_v = {s.strip() for s in args.viewports.split(",")}
        viewports = [v for v in VIEWPORTS if v[0] in want_v]

    pages = PAGES
    if args.only:
        want = {s.strip() for s in args.only.split(",")}
        pages = [p for p in PAGES if p[0] in want]

    tok = api("POST", "/api/auth/login",
              {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                             f"--remote-debugging-port={args.port}",
                             f"--user-data-dir=D:\\tmp-wb\\cdp-r93-{int(time.time())}",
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
            print("chrome CDP 没起来")
            return 2
        async with websockets.connect(ws_url, max_size=None) as ws:
            c = CDP(ws)
            for m in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
                await c.send(m)
            await c.send("Page.navigate", {"url": BASE + "/hud/blank.html"})
            await c.drain(1.0)
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'",
                        "returnByValue": True})

            # ---- A. 四视口加载审计
            for vname, w, h, dsf in viewports:
                await c.send("Emulation.setDeviceMetricsOverride",
                             {"width": w, "height": h, "deviceScaleFactor": dsf,
                              "mobile": w <= 480})
                for page, label in pages:
                    rec = await load_page(c, page, SLOW.get(page, 3.5))
                    rec["viewport"] = vname
                    rec["label"] = label
                    results.append(rec)
                    print(f"{vname:8s} {page:11s} {'OK' if not rec['issues'] else ' '.join(rec['issues'])}")
                    if vname in ("mobile", "small") and page in ("index", "copilot") and not args.skip_shots:
                        shot = await c.send("Page.captureScreenshot", {"format": "png"})
                        Path(rf"D:\tmp-wb\r93-{page}-{vname}.png").write_bytes(
                            base64.b64decode(shot["result"]["data"]))

            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": 1440, "height": 900, "deviceScaleFactor": 1.0, "mobile": False})
            await c.send("Runtime.evaluate", {"expression":
                        f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'",
                        "returnByValue": True})

            if not args.only_load:
                # ---- B. 点一下（真实鼠标事件）
                for page in TAP_PAGES:
                    rec = await tap_roundtrip(c, page, SLOW.get(page, 3.5))
                    results.append(rec)
                    print(f"tap      {page:11s} {'OK' if not rec['issues'] else ' '.join(rec['issues'])}"
                          f"  ← {rec.get('target')}")
                    # 点完可能已经跳走，回写 token 再继续
                    await c.send("Runtime.evaluate", {"expression":
                                f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'",
                                "returnByValue": True})
                # ---- C. 断网
                for page in ("index", "copilot", "files"):
                    rec = await offline(c, page, 3.0)
                    rec["viewport"] = "desktop"
                    results.append(rec)
                    print(f"offline  {page:11s} {'OK' if not rec['issues'] else ' '.join(rec['issues'])}"
                          f"  hint={rec.get('hint_visible')}")
                # ---- D. 登录态过期
                await c.send("Runtime.evaluate", {"expression":
                            f"localStorage.setItem('wb_token', {json.dumps(tok)}); 'ok'",
                            "returnByValue": True})
                for page in ("index", "copilot"):
                    rec = await expired(c, page, 3.5)
                    rec["viewport"] = "desktop"
                    results.append(rec)
                    print(f"expired  {page:11s} {'OK' if not rec['issues'] else ' '.join(rec['issues'])}"
                          f"  hint={rec.get('login_hint')}")
    finally:
        proc.kill()

    merged = results
    if args.merge and OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8")).get("results", [])
        except Exception:
            old = []
        key = lambda r: (r["page"], r["kind"], r.get("viewport"))   # noqa: E731
        fresh = {key(r): r for r in old}
        fresh.update({key(r): r for r in results})
        merged = list(fresh.values())

    summary = {
        "checks": len(merged),
        "viewports": [v[0] for v in VIEWPORTS],
        "ran": [v[0] for v in viewports],
        "ok": sum(1 for r in merged if not r["issues"]),
        "bad": [{"page": r["page"], "kind": r["kind"], "viewport": r.get("viewport"),
                 "issues": r["issues"]} for r in merged if r["issues"]],
        "warn": [{"page": r["page"], "kind": r["kind"], "viewport": r.get("viewport"),
                  "warnings": r["warnings"]} for r in merged if r.get("warnings")],
        "results": merged,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{summary['ok']}/{summary['checks']} 干净 · {len(summary['bad'])} 处问题 → {OUT}")
    return 0 if not summary["bad"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
