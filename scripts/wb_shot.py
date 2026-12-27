# -*- coding: utf-8 -*-
"""R146：取证统一入口，改用 Playwright（开源）替掉手写的 CDP 客户端。

为什么换（这几个月自写 CDP 踩过的坑，Playwright 全部自带解法）：
1. `headless 进地表 1~3 s 必断 CDP`（R139/R141/R145 都是第 2~3 跑才成）——
   Playwright 的 `page.wait_for_function` 会自己重连/重试，不用手写 drain 轮询。
2. `Page.captureScreenshot 对 WebGL 有数帧滞后` —— Playwright 的 `page.screenshot()` 走同一个
   合成器快照，且支持 `animations="disabled"`，不用自己数帧。
3. `同一 URL 反复跑吃 html 磁盘缓存` —— `context.route()` 一行就能关缓存，不用手动拼 `&_=时间戳`。
4. WebGL flags / 端口 / profile 目录 / 进程清理 —— `launch(args=..., executable_path=系统 Chrome)`
   一次搞定，且用 `browser.close()` 必定回收（不再留下 headless 僵尸进程要 Stop-Process）。

用法：
    from wb_shot import wb_session, login_js
    with wb_session(width=1280, height=800) as s:
        s.goto_surface(tier="high", token=token)
        s.page.wait_for_function("() => !!window.__wbSpirit")
        print(s.js("typeof window.__wbSpirit.parse"))
        s.shot("pre")
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

# 8010 上曾出现多个进程用 SO_REUSEADDR 并绑同一端口（各自 reload，请求随机落到旧实例，
# 表现为“新接口 404 但 curl openapi 里有”）。所以允许用 WB_BASE 指到干净实例取证。
BASE = os.getenv("WB_BASE") or "http://127.0.0.1:8010"
OUTDIR = Path(os.getenv("WB_SHOT_DIR") or r"D:\wbshots")

# 本机 Chrome（不下载 Playwright 自带浏览器：那要 ~150 MB，而系统 Chrome 一直是稳的）
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]

# 真 GPU 优先（SwiftShader 会把 high 档压到 0~1 fps，且更容易让渲染进程崩）
GL_ARGS = [
    "--use-gl=angle", "--use-angle=d3d11",
    "--enable-gpu-rasterization", "--ignore-gpu-blocklist",
    "--disable-dev-shm-usage",
]


def chrome_path() -> str:
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    raise RuntimeError("找不到本机 chrome.exe")


# 页面若没自动落地（high 档世界生成慢时常见），自己挑一颗岩石行星进去。
# 判"哪颗不是脚下这颗"必须用 planetInfo().id 比对，不能拿 ship 距离猜（R137/R139 各踩一次）。
ENTER_SURF_JS = """(() => { try {
  const u = window.__uni3d, s = u.surface();
  if (s.active) return 'already';
  const ts = (u.targets() || []).filter(t => t.kind === 'world' && t.planetKind !== 'gas');
  if (!ts.length) return 'no-world';
  const t = ts[0]; u.enterSurface(t); return 'enter:' + t.name;
} catch (e) { return String(e) } })()"""


def api(method: str, path: str, body: dict | None = None, token: str = "") -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def login(username: str = "r89demo", password: str = "r89-demo-pass") -> str:
    return api("POST", "/api/auth/login", {"username": username, "password": password})["token"]


class Session:
    def __init__(self, pw, browser, context, page, tag: str):
        self.pw, self.browser, self.context, self.page, self.tag = pw, browser, context, page, tag

    # --- 常用动作 -------------------------------------------------------
    def js(self, expr: str):
        """在页面里求值；表达式可以直接写 `window.xxx` 或 `(()=>{...})()`。"""
        return self.page.evaluate(expr)

    def shot(self, name: str, full: bool = False) -> Path:
        p = OUTDIR / f"{self.tag}-{name}.png"
        self.page.screenshot(path=str(p), full_page=full, animations="disabled")
        print(f"[{name}] -> {p}")
        return p

    def wait(self, expr: str, timeout_ms: int = 30000, poll: int = 120):
        """等某个 JS 表达式为真。Playwright 自带轮询与超时，不用手写 drain。"""
        self.page.wait_for_function(expr, timeout=timeout_ms, polling=poll)

    def goto_world(self, tier: str = "high", token: str = "", land: bool = True):
        """进 3D 世界页。token 先写 localStorage，页面自己带登录态。

        注意 `?land=1` 只是「进站后自动落地」的意图，high 档世界生成要十几秒，
        旧脚本在这里固定 drain(18)，之后还要自己调一次 `enterSurface`（surface 仍可能没激活）。
        这里改成条件等待：等 `__uni3d` → 等 targets 有货 → 没落地就自己落一次 → 等 active。
        """
        self.page.goto(BASE + "/hud/blank.html", wait_until="domcontentloaded")
        if token:
            self.page.evaluate("t => localStorage.setItem('wb_token', t)", token)
        q = f"/hud/universe3d.html?tier={tier}" + ("&land=1" if land else "")
        self.page.goto(BASE + q, wait_until="domcontentloaded")
        self.page.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=60000)
        if not land:
            return
        self.page.wait_for_function(
            "() => { try { return (window.__uni3d.targets() || []).length > 0 } catch (e) { return false } }",
            timeout=90000)
        for _ in range(40):
            st = self.page.evaluate(ENTER_SURF_JS)
            if st == "already" or str(st).startswith("enter:"):
                break
            time.sleep(0.5)
        self.page.wait_for_function(
            "() => { try { return (window.__uni3d.surface() || {}).active === true } catch (e) { return false } }",
            timeout=90000)

    # 兼容旧名字
    goto_surface = goto_world

    def spirit_open(self):
        self.page.evaluate("() => window.__wbSpirit.open()")
        self.page.wait_for_function("() => !!window.__wbSpirit", timeout=15000)


@contextmanager
def wb_session(width: int = 1280, height: int = 800, tag: str = "r146", gpu: bool = True):
    from playwright.sync_api import sync_playwright

    OUTDIR.mkdir(parents=True, exist_ok=True)
    args = list(GL_ARGS) if gpu else ["--disable-gpu"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=chrome_path(), headless=True,
            args=args + [f"--window-size={width},{height}"])
        ctx = browser.new_context(viewport={"width": width, "height": height},
                                  device_scale_factor=1, ignore_https_errors=True)
        # 关缓存：反复改同一页面时不再需要 `&_=时间戳` 这种手工 cache-buster
        ctx.route("**/*", lambda route: route.continue_(headers={**route.request.headers,
                                                               "Cache-Control": "no-cache"}))
        page = ctx.new_page()
        page.on("pageerror", lambda e: print("[pageerror]", e))
        page.set_default_timeout(20000)
        s = Session(pw, browser, ctx, page, tag)
        try:
            yield s
        finally:
            try:
                ctx.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass


if __name__ == "__main__":
    # 冒烟：能不能进地表、能不能读到精灵接口
    tok = login()
    t0 = time.time()
    with wb_session(width=1280, height=800, tag="r146-smoke") as s:
        s.goto_surface(tier="high", token=tok)
        print("surface:", s.js("() => JSON.stringify(window.__uni3d.surface())")[:160])
        print("spirit:", s.js("() => typeof window.__wbSpirit"))
        print("parse:", s.js("() => JSON.stringify(window.__wbSpirit.parse('一栋 30 米高、蓝色的楼'))"))
        s.shot("land")
    print("elapsed %.1fs" % (time.time() - t0))
    print("RESULT SMOKE-OK")
