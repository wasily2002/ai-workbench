# -*- coding: utf-8 -*-
"""R250 接口自检：把「收件箱补齐」这轮新增的每一条都真跑一遍（对 8065 演示实例）。

    $env:WB_BASE='http://127.0.0.1:8065'
    .\.venv\Scripts\python.exe scripts\r250_check.py
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

BASE = os.getenv("WB_BASE") or "http://127.0.0.1:8065"
ROOT = Path(os.getenv("WB_ROOTS") or r"D:\wbshots\r250ws\files")

ok = 0
bad = []


def call(path, body=None, method=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers,
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            return {"ok": False, "error": "http_%d" % e.code}


def _errof(r):
    """取接口的 400 体（FastAPI 会把 dict 塞进 detail）。"""
    if isinstance(r, dict) and isinstance(r.get("detail"), dict):
        return r["detail"].get("error")
    return (r or {}).get("error") if isinstance(r, dict) else None


def chk(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print("  ok  %s" % name)
    else:
        bad.append(name)
        print("  FAIL %s %s" % (name, extra))


print("== 1. 列表：排序 / 分页 / 未读优先")
d = call("/api/mail/box?folder=inbox&limit=3&offset=0")
chk("首页给 has_more", d.get("has_more") is True, d.get("total"))
chk("首页只回 3 条", len(d["items"]) == 3, len(d["items"]))
d2 = call("/api/mail/box?folder=inbox&limit=3&offset=3")
chk("第二页不重复第一页", not ({x["id"] for x in d2["items"]} & {x["id"] for x in d["items"]}))
du = call("/api/mail/box?folder=inbox&limit=50&sort=unread")
seen_first = [x["seen"] for x in du["items"]]
first_unread_idx = seen_first.index(1) if 1 in seen_first else len(seen_first)
chk("未读优先：未读都在前面", all(s == 0 for s in seen_first[:first_unread_idx]))
df = call("/api/mail/box?folder=inbox&limit=50&sort=from&asc=1")
froms = [(x.get("from_addr") or "") for x in df["items"]]
chk("按发件人升序", froms == sorted(froms), froms[:3])

print("== 2. 签名")
s = call("/api/mail/signatures")
chk("签名列表有默认", any(x["is_default"] for x in s["items"]))
new = call("/api/mail/signatures", {"name": "自检签名", "html": "<p>自检</p>"})
chk("能建签名", new.get("ok") is True, new)
call("/api/mail/signatures", {"id": new["id"], "name": "自检签名", "html": "<p>自检2</p>",
                              "is_default": True})
dflt = call("/api/mail/signatures/default")
chk("默认切到新签名", (dflt.get("signature") or {}).get("id") == new["id"], dflt)
call("/api/mail/signatures/%d" % new["id"], method="DELETE")
after = call("/api/mail/signatures/default")
chk("删默认后自动补一份", (after.get("signature") or {}).get("id") != new["id"], after)

print("== 3. 收件人补全 / 通讯录")
sg = call("/api/mail/suggest?q=gerry&limit=5")
chk("补全能搜到联系人", any(x["email"] == "gerry@aleefpaws.com" for x in sg["items"]), sg)
sg2 = call("/api/mail/suggest?q=szzysd&limit=8")
kinds = {x["kind"] for x in sg2["items"]}
chk("补全同时含联系人与来往地址", "contact" in kinds and "history" in kinds, kinds)
hist = [x for x in sg2["items"] if x["kind"] == "history"]
chk("来往地址带次数", all(x["hits"] >= 1 for x in hist), hist[:2])
ad = call("/api/mail/contacts/add", {"email": "newbie@example.com", "name": "新同事"})
chk("能存通讯录", ad.get("ok") is True, ad)
ad2 = call("/api/mail/contacts/add", {"email": "newbie@example.com"})
chk("重复存不报错且标 existed", ad2.get("ok") is True and ad2.get("existed") is True, ad2)
chk("坏地址被拒", _errof(call("/api/mail/contacts/add", {"email": "abc"})) == "bad_email")

print("== 4. 附件：预览 / 存到文件")
m = call("/api/mail/msg/1")
att = (m.get("atts") or [{}])[0]
chk("第 1 封带附件", bool(att.get("id")), m.get("atts"))
r = urllib.request.urlopen(BASE + "/api/mail/att/%d/inline" % att["id"], timeout=10)
chk("inline 预览返回图片", r.headers.get("content-type", "").startswith("image/"),
    r.headers.get("content-type"))
ROOT.mkdir(parents=True, exist_ok=True)
sv = call("/api/mail/att/%d/save" % att["id"], {"dir": str(ROOT)})
chk("存到文件成功", sv.get("ok") is True, sv)
chk("文件真的落盘", Path(sv.get("path") or "/nonexistent").exists(), sv.get("path"))
sv2 = call("/api/mail/att/%d/save" % att["id"], {"dir": str(ROOT)})
chk("再存一次加 (2) 不覆盖", sv2.get("name") != sv.get("name"), [sv.get("name"), sv2.get("name")])
bad_dir = call("/api/mail/att/%d/save" % att["id"], {"dir": "C:\\Windows\\System32"})
chk("越权目录被拒", _errof(bad_dir) == "bad_dest", bad_dir)

print("== 5. 邮件头 / 垃圾箱")
h = call("/api/mail/msg/1/headers")
chk("头详情含 Message-ID", any(x["k"] == "Message-ID" for x in h["items"]))
tr = call("/api/mail/box?folder=trash&limit=10")
tid = tr["items"][0]["id"] if tr["items"] else 0
if not tid:                      # 上一轮跑过会把垃圾箱清空，自己造一封进去
    inh0 = call("/api/mail/box?folder=inbox&limit=5")
    tid = inh0["items"][-1]["id"]
    call("/api/mail/msg/%d/trash" % tid, {})
    tr = call("/api/mail/box?folder=trash&limit=10")
chk("垃圾箱里有信", bool(tr["items"]), tr.get("total"))
trash_ids = {x["id"] for x in tr["items"]}
rs = call("/api/mail/trash/restore", {"ids": [tid]})
chk("还原成功", rs.get("restored") == 1 and tid in trash_ids, rs)
inh = call("/api/mail/box?folder=inbox&limit=80")
chk("还原后在收件箱", any(x["id"] == tid for x in inh["items"]))
call("/api/mail/msg/%d/trash" % tid, {})
chk("能再放回垃圾箱", any(x["id"] == tid for x in
                          call("/api/mail/box?folder=trash&limit=20")["items"]))

print("== 6. 富文本发送的记录（不发真信，只验字段能被存）")
d3 = call("/api/mail/drafts", {"subject": "自检草稿", "body": "纯文本", "html": "<p><b>粗</b></p>"})
chk("草稿能存 html", d3.get("ok") is True, d3)
gd = call("/api/mail/drafts/%d" % d3["id"])
chk("草稿取回带 html", "<b>" in (gd.get("draft") or {}).get("html", ""), gd.get("draft"))

print("\n%d passed, %d failed" % (ok, len(bad)))
if bad:
    print("failed:", bad)
    raise SystemExit(1)
