# -*- coding: utf-8 -*-
"""R251 收壳自检：旧浅色页是否都跳进工作台、新页是否在、本机信任开关是否落库生效。

用法：`$env:WB_BASE='http://127.0.0.1:8066'; python scripts/r251_check.py`
不跟随重定向（allow_redirects=False），只看"是不是 307 到该去的地方"。
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8013").rstrip("/")
PASS, FAIL = [], []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_op = urllib.request.build_opener(NoRedirect)


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        with _op.open(r, timeout=12) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def ok(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok  " if cond else "  FAIL") + "  " + name + (("  · " + str(extra)) if extra and not cond else ""))


def red(path, want):
    st, hd, _ = req("GET", path)
    loc = hd.get("location") or hd.get("Location") or ""
    ok("%s → %s" % (path, want), st in (301, 302, 307, 308) and loc.endswith(want),
       "%s %s" % (st, loc))


print("== 1. 旧浅色页全部收壳（307 进工作台）")
for old, new in [
    ("/static/app.html", "/hud/home.html"),
    ("/app.html", "/hud/home.html"),
    ("/static/admin.html", "/hud/admin.html"),
    ("/admin.html", "/hud/admin.html"),
    ("/static/inbox.html", "/hud/inbox.html"),
    ("/inbox.html", "/hud/inbox.html"),
    ("/static/invoices.html", "/hud/finance.html"),
    ("/invoices.html", "/hud/finance.html"),
    ("/static/index.html", "/hud/home.html"),
    ("/static/dashboard.html", "/hud/home.html"),
    ("/static/licensing.html", "/hud/pay.html"),
    ("/static/compliance.html", "/hud/finance.html"),
    ("/static/rules.html", "/hud/settings.html"),
    ("/static/universe.html", "/hud/universe3d.html?enter=1"),
    ("/static/world_runner.html", "/hud/universe3d.html?enter=1"),
]:
    red(old, new)

print("== 2. 商机整套已删（页面 307、接口 404）")
red("/hud/crm.html", "/hud/mail.html")
st, _, _ = req("GET", "/api/crm/pipelines")
ok("GET /api/crm/* 404", st == 404, st)

print("== 3. 新页与公众页都在")
for p in ["/hud/admin.html", "/hud/inbox.html", "/hud/finance.html", "/hud/settings.html",
          "/hud/mail.html", "/login.html", "/reset.html", "/offline.html"]:
    st, _, _ = req("GET", p)
    ok("GET " + p, st == 200, st)

print("== 4. 审批与举报接口可读（本机信任下不需要登录）")
st, _, b = req("GET", "/api/admin/approvals")
ok("GET /api/admin/approvals", st == 200, st)
st, _, b = req("GET", "/api/admin/reports")
ok("GET /api/admin/reports", st == 200, st)

print("== 5. 本机信任开关：读得到、能写、写完立即生效")
st, _, b = req("GET", "/api/local-trust")
j = json.loads(b or b"{}")
ok("GET /api/local-trust", st == 200 and j.get("ok") is True, b[:200])
ok("默认是开", j.get("enabled") is True, j)
st, _, b = req("POST", "/api/local-trust", {"enabled": False})
j2 = json.loads(b or b"{}")
ok("关掉后 enabled=False", st == 200 and j2.get("enabled") is False, b[:200])
ok("来源变成 setting", j2.get("source") == "setting", j2)
st, _, b = req("POST", "/api/local-trust", {"enabled": True})
j3 = json.loads(b or b"{}")
ok("再打开 enabled=True", st == 200 and j3.get("enabled") is True, b[:200])
st, _, b = req("POST", "/api/local-trust", {"enabled": "yes"})
ok("非法值被拒", st == 200 and json.loads(b or b"{}").get("ok") is False, b[:120])

print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
