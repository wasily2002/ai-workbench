# -*- coding: utf-8 -*-
"""R248 接口自检（对运行中的实例打接口，不连邮件服务器）。

只打「读与配置类」接口；`/conv/{id}/ai`、`/conv/{id}/reply` 会真的走 SMTP，
不放在自检里（要试那两个，请在设置页里对真实账号手动点，或先改成 example.com 之类不可达地址）。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.getenv("WB_BASE") or "http://127.0.0.1:8061"
OK = []


def call(method, path, body=None, want=200):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    try:
        js = json.loads(raw.decode("utf-8"))
    except Exception:
        js = {"_raw": raw[:200].decode("utf-8", "replace")}
    return code, js


def check(name, cond, extra=""):
    OK.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra else ""))


def main():
    # 1 驱动配置读写
    c, j = call("GET", "/api/mail/driver")
    check("GET /api/mail/driver", c == 200 and "cfg" in j, str(j.get("cfg", {}).get("allow_mode")))
    c, j = call("POST", "/api/mail/driver", {"enabled": True, "allow_mode": "tag", "subject_tag": "[WB]",
                                             "max_turns": 6, "interval_sec": 120})
    check("POST /api/mail/driver", c == 200 and j.get("cfg", {}).get("enabled") is True)

    # 2 会话列表 / 详情
    c, j = call("GET", "/api/mail/conv/list?limit=20")
    items = j.get("items") or []
    check("GET /api/mail/conv/list", c == 200 and isinstance(items, list), f"{len(items)} 条会话")
    check("列表带驱动判定字段", all("drive" in x and "drive_reason" in x for x in items) if items else True)
    if items:
        cid = items[0]["id"]
        c, d = call("GET", f"/api/mail/conv/{cid}")
        check("GET /api/mail/conv/{id}", c == 200 and d.get("ok") is True and d.get("messages"),
              f"{len(d.get('messages') or [])} 封")
    # 3 静态段不被当成 conv_id
    c, j = call("POST", "/api/mail/conv/ingest?limit=50")
    check("POST /api/mail/conv/ingest", c == 200 and j.get("ok") is True, f"ingested={j.get('ingested')}")
    # 4 关掉驱动时 run 应明确说明，不假装跑过
    call("POST", "/api/mail/driver", {"enabled": False})
    c, j = call("POST", "/api/mail/conv/run?limit=3")
    check("驱动关闭时 run 明说不跑", c == 200 and j.get("cfg_enabled") is False, str(j.get("note")))
    call("POST", "/api/mail/driver", {"enabled": True})

    # 5 落点偏好 + 根路径跳转
    c, j = call("POST", "/api/ui/prefs", {"landing": "mailchat"})
    check("POST /api/ui/prefs", c == 200 and j.get("landing") == "mailchat")
    req = urllib.request.Request(BASE + "/", method="GET")
    opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler)
    try:
        with opener.open(req, timeout=10) as r:
            final = r.geturl()
    except Exception as e:
        final = f"ERR {e}"
    check("根路径按落点跳转", "mailchat.html" in final, final)
    call("POST", "/api/ui/prefs", {"landing": "world"})

    # 6 页面存在
    for p in ("/hud/mailchat.html", "/hud/settings.html"):
        c, _ = call("GET", p)
        check("页面 " + p, c == 200)

    bad = [x for x in OK if not x[1]]
    print(f"\n{len(OK) - len(bad)}/{len(OK)} 通过")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
