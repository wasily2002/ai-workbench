# -*- coding: utf-8 -*-
"""R244 取证：CNC 加工仿真从工作台整体删除后，老链接与老接口的表现。

跑法（实例已在 8054 起来）：
  $env:PYTHONPATH='D:\wasily-work\ai-workbench'; $env:WB_BASE='http://127.0.0.1:8054'
  .\.venv\Scripts\python.exe scripts\r244_audit.py
"""
from __future__ import annotations

import json
import os
import sys

import urllib.error
import urllib.request

os.environ.setdefault("WB_BASE", "http://127.0.0.1:8054")
os.environ.setdefault("WB_SHOT_DIR", r"D:\wbshots")
BASE = os.environ["WB_BASE"]
ROOT = r"D:\wasily-work\ai-workbench"

TARGETS = ["app/machining.py", "app/machining_api.py", "hud/machining.html",
           "hud/machining.js"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def status(url, follow=True):
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=10) as r:
            return r.status, r.headers.get("Location", ""), r.read(200).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), e.read(200).decode("utf-8", "ignore")


def scan_refs():
    """全仓再扫一遍：还有谁在提 machining / 加工仿真。"""
    hits = []
    for dirpath, dirnames, files in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in
                       (".git", ".venv", "node_modules", "__pycache__", "docs", "eval")]
        for f in files:
            if not f.endswith((".py", ".html", ".js", ".md")):
                continue
            p = os.path.join(dirpath, f)
            try:
                txt = open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            if "machining" in txt or "加工仿真" in txt:
                hits.append(os.path.relpath(p, ROOT))
    return hits


def main():
    out = {"files_present": {t: os.path.exists(os.path.join(ROOT, t)) for t in TARGETS}}
    out["refs"] = scan_refs()
    s1 = status(BASE + "/hud/machining.html", follow=False)
    out["page_old_link"] = {"status": s1[0], "location": s1[1]}
    s2 = status(BASE + "/hud/machining.html")
    out["page_after_follow"] = {"status": s2[0]}
    out["api_catalog"] = status(BASE + "/api/machining/catalog")[0]
    out["api_plan"] = status(BASE + "/api/machining/plan")[0]

    from wb_shot import wb_session
    with wb_session(width=1500, height=960, tag="r244") as s:
        s.page.goto(BASE + "/hud/home.html", wait_until="domcontentloaded")
        s.wait("() => !!document.getElementById('hudNav')")
        s.js("() => { const f = document.getElementById('wbFold'); if (f && localStorage.getItem('wb_more_folded')==='1') f.click(); }")
        nav = s.js("() => document.getElementById('hudNav').innerText")
        out["nav_text_has_machining"] = ("加工" in nav) or ("仿真" in nav)
        out["nav_text"] = nav.replace("\n", " | ")
        s.shot("a-home-nav")
        print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
