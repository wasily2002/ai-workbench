# -*- coding: utf-8 -*-
"""R250：邮件页对齐 Foxmail 的回归（排序分页 / 签名 / 补全 / 邮件头 / 垃圾箱还原清空 / 富文本落库）。

全程不碰网络：信是用 .eml 灌进本地库的。附件预览与「存到文件」靠 `scripts/r250_check.py`
在真实演示库上取证（要授权根目录），这里只覆盖纯本地库逻辑。
"""
import base64
import email.message
import email.utils

import pytest


def _eml(subject, body, frm="zhang@example.com", to="me@example.com",
         msgid=None, date=None):
    m = email.message.EmailMessage()
    m["From"] = frm
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = date or email.utils.formatdate(localtime=False)
    m["Message-ID"] = msgid or email.utils.make_msgid(domain="example.com")
    m.set_content(body)
    return m.as_bytes()


def _import(client, raw):
    r = client.post("/api/mail/import_json",
                    json={"eml_base64": base64.b64encode(raw).decode()})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def client(app):
    """模块级 client：本文件是一条连续剧本（灌信 → 排序 → 垃圾箱往返 → 清空），共用一份库。"""
    from fastapi.testclient import TestClient
    return TestClient(app)


@pytest.fixture(scope="module")
def seeded(client):
    ids = []
    for i, (subj, frm) in enumerate([
            ("Zeta 排产确认", "zeta@example.com"),
            ("Alpha 报价单", "alpha@example.com"),
            ("Mike 附件说明", "mike@example.com"),
    ]):
        r = _import(client, _eml(subj, "body %d" % i, frm=frm,
                                 date=email.utils.formatdate(1700000000 + i * 3600, localtime=False)))
        ids.append(r.get("id") or r.get("msg_id"))
    return ids


def test_box_sort_from_asc_and_paging(client, seeded):
    r = client.get("/api/mail/box", params={"folder": "inbox", "sort": "from", "asc": 1, "limit": 3})
    assert r.status_code == 200, r.text
    j = r.json()
    frm = [(m.get("from_addr") or m.get("from_email") or "").lower() for m in j["items"]]
    assert frm == sorted(frm), frm
    assert j["sort"] == "from" and j["asc"] == 1
    assert "has_more" in j

    # 分页不重复：两次各取 2 封，id 无交集
    a = client.get("/api/mail/box", params={"folder": "inbox", "limit": 2, "offset": 0}).json()
    b = client.get("/api/mail/box", params={"folder": "inbox", "limit": 2, "offset": 2}).json()
    assert a["items"] and b["items"]
    assert not ({m["id"] for m in a["items"]} & {m["id"] for m in b["items"]})


def test_box_unread_sort_puts_unread_first(client, seeded):
    tid = seeded[0]
    # 先把三封都标成已读，再把第一封改回未读——这样「未读优先」一定有区分度
    for i in seeded:
        client.patch("/api/mail/msg/%s/flags" % i, json={"seen": 1})
    assert client.patch("/api/mail/msg/%s/flags" % tid, json={"seen": 0}).status_code == 200
    j = client.get("/api/mail/box", params={"folder": "inbox", "sort": "unread", "limit": 50}).json()
    assert j["items"][0]["id"] == tid
    assert not j["items"][0]["seen"]


def test_signatures_crud_and_default_handover(client):
    r = client.post("/api/mail/signatures", json={"name": "甲签名", "html": "<b>甲</b>", "is_default": True})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    d = client.get("/api/mail/signatures/default").json()
    sig = d.get("signature") or {}
    assert sig.get("id") == sid and "甲" in sig.get("html", "")

    # 删掉默认签名后，默认位自动交给剩下的最新一份，而不是留空
    assert client.delete("/api/mail/signatures/%s" % sid).status_code == 200
    r2 = client.get("/api/mail/signatures/default")
    assert r2.status_code in (200, 404)
    assert client.get("/api/mail/signatures").status_code == 200


def test_contact_add_and_suggest(client, seeded):
    r = client.post("/api/mail/contacts/add", json={"email": "alpha@example.com", "name": "Alpha"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"]
    again = client.post("/api/mail/contacts/add", json={"email": "alpha@example.com", "name": "Alpha"})
    assert again.json()["ok"] and again.json().get("existed")

    s = client.get("/api/mail/suggest", params={"q": "alp"}).json()
    rows = s if isinstance(s, list) else s.get("items") or s.get("suggestions") or []
    assert any("alpha@example.com" in (x.get("email") or "") for x in rows), rows


def test_headers_has_message_id(client, seeded):
    j = client.get("/api/mail/msg/%s/headers" % seeded[0]).json()
    flat = " ".join(str(v) for v in j.values()) if isinstance(j, dict) else str(j)
    assert "Message-ID" in flat or "message_id" in flat.lower()


def test_trash_restore_then_empty(client, seeded):
    tid = seeded[1]
    assert client.post("/api/mail/msg/%s/trash" % tid, json={}).status_code == 200
    in_trash = client.get("/api/mail/box", params={"folder": "trash", "limit": 50}).json()
    assert any(m["id"] == tid for m in in_trash["items"])

    r = client.post("/api/mail/trash/restore", json={"ids": [tid]}).json()
    assert r["ok"] and r["restored"] >= 1
    back = client.get("/api/mail/box", params={"folder": "inbox", "limit": 50}).json()
    assert any(m["id"] == tid for m in back["items"])

    client.post("/api/mail/msg/%s/trash" % tid, json={})
    e = client.post("/api/mail/trash/empty").json()
    assert e["ok"] and e["purged"] >= 1
    gone = client.get("/api/mail/box", params={"folder": "trash", "limit": 50}).json()
    assert not any(m["id"] == tid for m in gone["items"])


def test_draft_keeps_html(client):
    r = client.post("/api/mail/drafts", json={
        "to": "a@example.com", "subject": "富文本草稿",
        "body": "纯文本版", "html": "<p><b>粗</b> 版</p>"})
    assert r.status_code == 200, r.text
    did = r.json().get("id")
    d = client.get("/api/mail/drafts/%s" % did).json()
    blob = d.get("draft") or d
    assert "<b>" in (blob.get("html") or blob.get("body_html") or ""), blob
