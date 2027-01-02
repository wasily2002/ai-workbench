# -*- coding: utf-8 -*-
"""R245 取证：状态页搬进工作台后，老地址跳不跳、新页有没有左侧菜单、有没有弹浏览器的地方。

跑法（实例已在 8055 起来）：
  $env:PYTHONPATH='D:\wasily-work\ai-workbench'; $env:WB_BASE='http://127.0.0.1:8055'
  .\.venv\Scripts\python.exe scripts\r245_status.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

os.environ.setdefault("WB_BASE", "http://127.0.0.1:8055")
os.environ.setdefault("WB_SHOT_DIR", r"D:\wbshots")
BASE = os.environ["WB_BASE"]
ROOT = r"D:\wasily-work\ai-workbench"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def status(url, follow=True):
    op = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    try:
        with op.open(url, timeout=12) as r:
            return r.status, r.headers.get("Location", ""), r.read(400).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), e.read(200).decode("utf-8", "ignore")


def shell_audit():
    """hud 下每个页面是否都挂统一导航；web 下还有哪些独立页（不在工作台外壳里）。"""
    hud = os.path.join(ROOT, "hud")
    no_nav = []
    for n in sorted(os.listdir(hud)):
        if not n.endswith(".html"):
            continue
        t = open(os.path.join(hud, n), encoding="utf-8", errors="ignore").read()
        if 'id="hudNav"' not in t or "nav.js" not in t:
            no_nav.append(n)
    web = os.path.join(ROOT, "web")
    legacy = sorted(n for n in os.listdir(web) if n.endswith(".html"))
    return {"hud_pages_without_nav": no_nav, "web_html_pages": legacy}


def main():
    out = {"status_old": {}, "shell": shell_audit()}
    for p in ("/status.html", "/static/status.html"):
        s = status(BASE + p, follow=False)
        out["status_old"][p] = {"status": s[0], "location": s[1]}
    out["status_new"] = status(BASE + "/hud/status.html")[0]

    from wb_shot import wb_session
    with wb_session(width=1500, height=960, tag="r245") as s:
        s.page.goto(BASE + "/hud/status.html", wait_until="domcontentloaded")
        s.wait("() => !!document.getElementById('hudNav') && document.getElementById('hudNav').innerText.length > 10")
        s.wait("() => document.getElementById('healthPill').textContent !== '读取中'", timeout_ms=20000)
        out["nav_has_status"] = "运行状态" in s.js("() => document.getElementById('hudNav').innerText")
        out["health_pill"] = s.js("() => document.getElementById('healthPill').textContent")
        out["task_sum"] = s.js("() => document.getElementById('task-sum').textContent")
        out["provider_rows"] = s.js("() => document.querySelectorAll('#providers .row').length")
        out["nav_width_px"] = s.js("() => document.getElementById('hudNav').getBoundingClientRect().width")
        s.shot("a-status")
        # 老地址跳转后落到这里（真浏览器验证一遍）
        s.page.goto(BASE + "/status.html", wait_until="domcontentloaded")
        s.wait("() => location.pathname === '/hud/status.html'")
        out["old_url_lands_on"] = s.js("() => location.pathname")
        print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
