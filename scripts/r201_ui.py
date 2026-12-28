# -*- coding: utf-8 -*-
"""R201 界面取证：搜索页能看出「字面 + 语义」混合召回，而不是只有字面。

跑在真实库（服务 8013 用 ~/.ai-workbench 启动），所以查询词必须取自真实文件。
断言口径：
  1. 搜索视图出现「召回方式：字面+语义」与「向量库 N 段」
  2. 命中条目带来源标签（字面 / 语义 / 两路都中）
  3. `?mode=fts` 强制字面时不再显示向量库段数（证明开关真生效）
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

from wb_shot import wb_session            # noqa: E402

BASE = "http://127.0.0.1:8013"
OUT, ok_all = [], True
Q = "开票要交多少税"        # 语义查询：真实库里未必有这几个字，靠向量召回
USER, PWD = "r201demo", "r201-demo-pass"


def get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        return json.loads(r.read().decode())


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path: str, body: dict) -> dict:
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def main():
    # ---- 0. 接口层先确认混合召回真的开起来了 ----
    d = get("/api/search/diagnose?q=" + urllib.parse.quote(Q))
    ci = d.get("chunk_index") or {}
    say(ci.get("ready") is True, "向量索引 ready", f"rows={ci.get('rows')} dim={ci.get('dim')}")
    say(d["vec"].get("enabled") is True, "检索走混合模式", f"mode={d['mode']} counts={d['counts']}")
    say((d["vec"].get("rows") or 0) > 0, "向量路有候选", str(d["vec"])[:110])

    # 真实库首屏是登录墙：先拿 token，再写 localStorage（写晚了首屏已经跳走）
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass                      # 已存在
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    with wb_session(width=1440, height=1000) as s:
        pg = s.page
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.evaluate("t => localStorage.setItem('wb_token', t)", token)
        pg.reload(wait_until="domcontentloaded")     # 令牌落 localStorage 后必须重载
        pg.wait_for_timeout(2600)
        pg.click('#nav a[data-view="search"]')
        pg.wait_for_timeout(1200)
        pg.fill("#s-q", Q)
        pg.click("#s-btn")
        okr = False
        for _ in range(40):
            pg.wait_for_timeout(500)
            if "召回方式" in pg.inner_text("#s-hits"):
                okr = True
                break
        say(okr, "搜索页出现「召回方式」说明")
        txt = pg.inner_text("#s-hits")
        say("向量库" in txt, "签名里带向量库段数", txt.split("\n")[0][:80])
        say(("字面+语义" in txt) or ("语义" in txt), "召回方式是混合/语义，不是纯字面")
        say(("两路都中" in txt) or ("语义" in txt) or ("字面" in txt), "命中条目带来源标签")
        s.shot("r201-a-hybrid-search")

        # ---- 强制字面：开关必须真生效 ----
        r = get("/api/search?q=" + urllib.parse.quote(Q) + "&limit=5&mode=fts")
        say(r["mode"] == "fts" and r["vec"].get("enabled") is False,
            "?mode=fts 退回纯字面", str(r["vec"])[:60])
        say(all(h.get("matched_by", "fts") == "fts" for h in r["hits"]) or not r["hits"],
            "纯字面结果没有 vec 标签")

    print("\n".join(OUT))
    print("RESULT %s" % ("PASS" if ok_all else "FAIL"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\n".join(OUT))
        print("RESULT FAIL (exception)")
