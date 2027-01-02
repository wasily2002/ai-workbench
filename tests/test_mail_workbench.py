# -*- coding: utf-8 -*-
"""R240：邮件工作台（Foxmail 级本地管理）回归。

覆盖：导入 .eml / 会话线程 / 文件夹体系 / FTS 中文搜索 / 已读星标 / 批量移动 /
规则过滤器（含幂等与 dry-run）/ 草稿 / 回复引用 / 导出再导入去重 / 未读汇总 / 彻底删除。
全程不碰网络：信是用 .eml 灌进本地库的，和真实 IMAP 收信走同一套解析器。
"""
import base64
import email.message
import email.utils

import pytest


def _eml(subject, body, frm="zhang@example.com", to="me@example.com",
         msgid=None, in_reply_to=None, refs=None, date=None, att=None):
    m = email.message.EmailMessage()
    m["From"] = frm
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = date or email.utils.formatdate(localtime=False)
    m["Message-ID"] = msgid or email.utils.make_msgid(domain="example.com")
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
    if refs:
        m["References"] = refs
    m.set_content(body)
    if att:
        m.add_attachment(att[1], maintype="application", subtype="octet-stream",
                         filename=att[0])
    return m.as_bytes()


def _import(client, raw, **kw):
    r = client.post("/api/mail/import_json",
                    json={"eml_base64": base64.b64encode(raw).decode(), **kw})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def client(app):
    """模块级 client：本文件是一段连续剧本（导入 → 归档 → 删除），必须共用一份库。"""
    from fastapi.testclient import TestClient
    return TestClient(app)


@pytest.fixture(scope="module")
def corpus(client):
    """一封原始报价邮件 + 一封回复（同会话）+ 一封带附件的发票邮件。"""
    a = _eml("报价单 R240", "附件是机加工报价，含材料费与工时费。",
             msgid="<m1@example.com>", date="Thu, 1 Jan 2026 09:00:00 +0800")
    b = _eml("Re: 报价单 R240", "收到，价格可以。",
             msgid="<m2@example.com>", in_reply_to="<m1@example.com>",
             refs="<m1@example.com>", date="Thu, 1 Jan 2026 10:00:00 +0800")
    c = _eml("发票与对账单", "本月对账单见附件。",
             msgid="<m3@example.com>", date="Fri, 2 Jan 2026 09:00:00 +0800",
             att=("bill.txt", b"amount=100.00"))
    out = {}
    for k, raw in (("a", a), ("b", b), ("c", c)):
        out[k] = _import(client, raw)
    out["raw"] = {"a": a, "b": b, "c": c}
    yield out


# ---------------------------------------------------------------- 文件夹 / 列表
def test_folders_have_system_and_views(client):
    items = client.get("/api/mail/folders").json()["items"]
    keys = {i["key"] for i in items}
    assert {"inbox", "sent", "drafts", "trash", "starred", "all", "att"} <= keys


def test_threads_fold_two_messages_into_one(client, corpus):
    inbox = next(i for i in client.get("/api/mail/folders").json()["items"]
                 if i["key"] == "inbox")
    assert inbox["total"] >= 3 and inbox["unread"] == inbox["total"]
    box = client.get("/api/mail/box?threads=1&folder=all").json()
    quote_thread = [t for t in box["items"] if "报价单 R240" in (t["subject"] or "")]
    assert quote_thread, box["items"][:3]
    t = quote_thread[0]
    assert t["count"] == 2, t
    assert t["thread_id"] == "<m1@example.com>"
    ids = t["ids"]
    flat = client.get("/api/mail/box?threads=0&folder=all").json()
    assert len(flat["items"]) >= 3
    th = client.get(f"/api/mail/thread/{t['thread_id']}").json()
    assert [x["id"] for x in th["items"]] == sorted(ids)


def test_chinese_fulltext_search(client, corpus):
    hit = client.get("/api/mail/box?q=对账单").json()
    assert hit["items"] and "对账单" in hit["items"][0]["subject"]
    # 正文里的词也能搜到（FTS 覆盖 body）
    assert client.get("/api/mail/box?q=工时费").json()["items"]
    # 附件名进索引
    assert client.get("/api/mail/box?q=bill").json()["items"]
    assert client.get("/api/mail/box?q=不存在的词xyz").json()["items"] == []


# ---------------------------------------------------------------- 已读 / 星标 / 批量
def test_flags_and_starred_view(client, corpus):
    mid = corpus["a"]["id"]
    client.patch(f"/api/mail/msg/{mid}/flags", json={"seen": True, "starred": True})
    starred = client.get("/api/mail/box?folder=starred").json()
    assert any(i["id"] == mid for i in starred["items"])
    unread_all = client.get("/api/mail/box?folder=inbox&unread=1").json()
    assert all(i["unread_count"] > 0 or not i["seen"] for i in unread_all["items"])


def test_custom_folder_move_and_batch(client, corpus):
    f = client.post("/api/mail/folders", json={"name": "客户往来"}).json()
    assert f["ok"] and f["key"].startswith("f:")
    ids = [corpus["a"]["id"], corpus["b"]["id"]]
    r = client.post("/api/mail/msg/batch",
                    json={"ids": ids, "op": "move", "value": f["key"]}).json()
    assert r["moved"] == 2
    # 这两封是同一会话；会话模式下 headline 只出最新那封，所以按 threads=0 看单封
    inside = client.get(f"/api/mail/box?folder={f['key']}&threads=0").json()
    assert {i["id"] for i in inside["items"]} >= set(ids)
    # 会话模式下同一文件夹只剩 1 行，且 count=2
    grouped = client.get(f"/api/mail/box?folder={f['key']}").json()
    assert len(grouped["items"]) == 1 and grouped["items"][0]["count"] == 2
    # 批量标已读
    r = client.post("/api/mail/msg/batch", json={"ids": ids, "op": "seen"}).json()
    assert r["updated"] == 2
    assert client.get(f"/api/mail/box?folder={f['key']}&unread=1").json()["items"] == []


# ---------------------------------------------------------------- 规则
def test_rules_dry_run_then_apply_once(client, corpus):
    folder = client.post("/api/mail/folders", json={"name": "发票"}).json()
    rid = client.post("/api/mail/rules", json={
        "name": "发票自动归档",
        "cond": {"subject_contains": "发票"},
        "act": {"move_to": folder["key"], "star": True},
    }).json()["id"]
    dry = client.post("/api/mail/rules/run", json={"dry_run": True}).json()
    assert dry["dry_run"] and dry["hits"][0]["matched"] >= 1
    # dry-run 不动邮件
    assert client.get(f"/api/mail/box?folder={folder['key']}").json()["items"] == []
    real = client.post("/api/mail/rules/run", json={}).json()
    assert real["hits"][0]["matched"] >= 1
    inside = client.get(f"/api/mail/box?folder={folder['key']}").json()
    assert inside["items"] and all(i["starred"] for i in inside["items"])
    # 幂等：同一批信不会再被扫第二遍
    again = client.post("/api/mail/rules/run", json={}).json()
    assert again["scanned"] == 0
    # 条件/动作缺一不可
    assert client.post("/api/mail/rules", json={"cond": {}, "act": {}}).status_code == 400
    assert client.delete(f"/api/mail/rules/{rid}").json()["ok"] is True


# ---------------------------------------------------------------- 草稿 / 引用 / 导出
def test_draft_save_update_and_list(client):
    d = client.post("/api/mail/drafts", json={
        "to": "zhang@example.com", "subject": "草稿测试", "body": "半成品"}).json()
    assert d["ok"]
    d2 = client.post("/api/mail/drafts", json={
        "id": d["id"], "to": "zhang@example.com", "subject": "草稿测试 v2",
        "body": "写完了"}).json()
    assert d2["id"] == d["id"]
    got = client.get(f"/api/mail/drafts/{d['id']}").json()
    # 取出时摊平成一层：draft 里直接是 to/cc/subject/body/atts
    assert got["draft"]["subject"] == "草稿测试 v2"
    assert got["draft"]["body"] == "写完了"
    drafts = client.get("/api/mail/box?folder=drafts").json()
    assert any(i["id"] == d["id"] for i in drafts["items"])


def test_quote_reply_and_forward(client, corpus):
    q = client.get(f"/api/mail/msg/{corpus['a']['id']}/quote?mode=reply").json()
    assert q["subject"].startswith("Re: ")
    assert "zhang@example.com" in q["to"]
    assert "报价单 R240" in q["quote"] and "-----原始邮件-----" in q["quote"]
    assert q["in_reply_to"] == "<m1@example.com>"
    fw = client.get(f"/api/mail/msg/{corpus['a']['id']}/quote?mode=forward").json()
    assert fw["subject"].startswith("Fw: ") and fw["to"] == ""


def test_export_eml_roundtrip_and_dedupe(client, corpus):
    mid = corpus["c"]["id"]
    r = client.get(f"/api/mail/msg/{mid}/eml")
    assert r.status_code == 200 and b"bill.txt" in r.content
    again = _import(client, r.content)
    assert again.get("duplicate") is True and again["id"] == mid


# ---------------------------------------------------------------- 未读 / 垃圾箱
def test_unread_summary_and_purge(client, corpus):
    s = client.get("/api/mail/unread").json()
    assert isinstance(s["total"], int) and s["total"] >= 1
    mid = corpus["c"]["id"]
    assert client.post(f"/api/mail/msg/{mid}/trash").json()["trashed"] == 1
    assert client.get("/api/mail/box?folder=trash").json()["items"]
    # 垃圾箱里再删 = 彻底删除，FTS 同步清
    assert client.post(f"/api/mail/msg/{mid}/purge").json()["purged"] == 1
    assert client.get(f"/api/mail/msg/{mid}").json().get("ok") is False
    assert not client.get("/api/mail/box?q=bill&folder=all").json()["items"]
