"""R248：邮箱驱动对话 —— 归集 / 判定 / 回信 / 上限 / 接口。

一律不连真服务器：SMTP 与 AI 都在测试里被替换成假的。
（这是这轮最要紧的一条测试口径：能真发信的代码，测试里绝不许真发。）
"""
from __future__ import annotations

import itertools

import pytest

from app.db import get_conn, apply_migrations

_SEQ = itertools.count(1)


@pytest.fixture(autouse=True)
def _migrated():
    apply_migrations()


def _acct():
    with get_conn() as c:
        r = c.execute("SELECT id FROM mail_accounts LIMIT 1").fetchone()
        if r:
            return r[0]
        return c.execute(
            "INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,"
            "smtp_host,smtp_port,smtp_mode,username,secret_enc) "
            "VALUES ('我','me@example.com','custom','imap.example.com',993,1,"
            "'smtp.example.com',465,'ssl','me@example.com','x')").lastrowid


def _msg(subject, body, from_addr="client@example.com", folder="inbox", mid=None, sent="2027-01-02T10:00:00+00:00"):
    aid = _acct()
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO mail_msgs(account_id, folder, uid, msgid, from_addr, from_name, to_addrs,
                 subject, sent_at, snippet, body_text, seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
            (aid, folder, f"u-{next(_SEQ)}-{folder}", mid or f"<{next(_SEQ)}@example.com>",
             from_addr, "客户", "me@example.com", subject, sent, (body or "")[:80], body))
        c.commit()
        return cur.lastrowid


def _cfg(**kw):
    from app import mail_driver
    base = {"enabled": True, "allow_mode": "tag", "subject_tag": "[WB]", "auto_reply": True,
            "reply_quoted": True, "interval_sec": 120, "max_turns": 6, "signature": ""}
    base.update(kw)
    return mail_driver.save_cfg(base)


def _fake_all(monkeypatch, answer="好的，我这边确认一下再回复你。"):
    """把 SMTP 与 AI 都换成假的，返回记录器。"""
    from app import ai_copilot, mail_api
    sent = []

    def fake_smtp(acc, to, cc, subject, body, in_reply_to="", atts=None, html=None, bcc=""):
        sent.append({"to": to, "subject": subject, "body": body, "in_reply_to": in_reply_to})
        return f"<fake-{len(sent)}@example.com>"

    def fake_respond(session_id, message, deep=False, confirm=False, route_text=None):
        return {"role": "assistant", "id": 1, "content": answer, "meta": {}}

    monkeypatch.setattr(mail_api, "_smtp_send", fake_smtp)
    monkeypatch.setattr(ai_copilot, "respond", fake_respond)
    return sent


# ---------------------------------------------------------------- 归集
def test_ingest_groups_same_subject_into_one_conv():
    from app import mail_driver
    _acct()
    _msg("报价 [WB]", "第一封")
    _msg("Re: 报价 [WB]", "第二封")
    r = mail_driver.ingest()
    assert r["ok"] and r["ingested"] >= 2
    with get_conn() as c:
        rows = c.execute("SELECT subject, (SELECT COUNT(*) FROM mail_conv_msgs m WHERE m.conv_id=mail_convs.id) n "
                         "FROM mail_convs").fetchall()
    hit = [x for x in rows if "报价" in (x[0] or "")]
    assert len(hit) == 1, f"同一话题被拆成了多条会话：{rows}"
    assert hit[0][1] == 2


def test_ingest_is_idempotent():
    from app import mail_driver
    _acct()
    _msg("话题A [WB]", "x")
    mail_driver.ingest()
    with get_conn() as c:
        n1 = c.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0]
    r = mail_driver.ingest()
    with get_conn() as c:
        n2 = c.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0]
    assert n1 == n2 and r["ingested"] == 0


def test_different_subjects_make_different_convs():
    from app import mail_driver
    _acct()
    _msg("话题甲 [WB]", "1")
    _msg("话题乙 [WB]", "2")
    mail_driver.ingest()
    with get_conn() as c:
        n = c.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0]
    assert n >= 2


def test_reply_direction_recorded_as_out():
    from app import mail_driver
    _acct()
    m = _msg("回信方向 [WB]", "x", folder="sent", from_addr="me@example.com")
    mail_driver.ingest()
    with get_conn() as c:
        row = c.execute("SELECT direction FROM mail_conv_msgs WHERE msg_id=?", (m,)).fetchone()
    assert row[0] == "out"


# ---------------------------------------------------------------- 判定
def test_should_drive_respects_tag_mode():
    from app import mail_driver
    c = _cfg(allow_mode="tag", subject_tag="[WB]")
    assert mail_driver.should_drive("a@b.com", "报价 [WB]", c)[0] is True
    assert mail_driver.should_drive("a@b.com", "周末吃饭", c)[0] is False


def test_should_drive_whitelist_empty_means_nobody():
    from app import mail_driver
    c = _cfg(allow_mode="whitelist", allow_list=[])
    ok, why = mail_driver.should_drive("a@b.com", "任意", c)
    assert ok is False and "白名单为空" in why


def test_should_drive_whitelist_hit_and_miss():
    from app import mail_driver
    c = _cfg(allow_mode="whitelist", allow_list=["boss@example.com"])
    assert mail_driver.should_drive("BOSS@example.com", "x", c)[0] is True
    assert mail_driver.should_drive("other@example.com", "x", c)[0] is False


def test_should_drive_off_when_disabled():
    from app import mail_driver
    c = _cfg(enabled=False)
    ok, why = mail_driver.should_drive("a@b.com", "报价 [WB]", c)
    assert ok is False and "未开启" in why


# ---------------------------------------------------------------- 回信
def test_ai_reply_sends_real_mail_and_marks_turns(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("要回 [WB]", "请报个价")
    m = _msg("要回 [WB]", "再问一次")   # 同话题第二封
    mail_driver.ingest()
    _cfg(allow_mode="tag", signature="")
    sent = _fake_all(monkeypatch, answer="收到，报价明天给你。")
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%要回%'").fetchone()[0]
    r = mail_driver.ai_reply(cid)
    assert r["ok"] is True, r
    assert sent and "收到，报价明天给你" in sent[0]["body"]
    assert sent[0]["to"] == "client@example.com"
    assert sent[0]["subject"].lower().startswith("re:")
    with get_conn() as c:
        cv = c.execute("SELECT turns,status FROM mail_convs WHERE id=?", (cid,)).fetchone()
        out = c.execute("SELECT by_ai, direction FROM mail_conv_msgs WHERE conv_id=? AND direction='out'",
                        (cid,)).fetchone()
        sent_copy = c.execute("SELECT folder, subject FROM mail_msgs WHERE to_addrs='client@example.com' "
                              "ORDER BY id DESC LIMIT 1").fetchone()
    assert cv[0] == 1 and cv[1] == "answered"
    assert out and out[0] == 1
    assert sent_copy[0] == "sent" and sent_copy[1].lower().startswith("re:")


def test_ai_reply_quotes_original(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("要引用 [WB]", "原始正文在这里")
    mail_driver.ingest()
    _cfg(allow_mode="tag", reply_quoted=True)
    sent = _fake_all(monkeypatch)
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%要引用%'").fetchone()[0]
    mail_driver.ai_reply(cid)
    assert "原始正文在这里" in sent[0]["body"]
    assert ">" in sent[0]["body"]


def test_ai_reply_stops_at_max_turns(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("限轮 [WB]", "继续问")
    mail_driver.ingest()
    _cfg(allow_mode="tag", max_turns=2)
    _fake_all(monkeypatch)
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%限轮%'").fetchone()[0]
        c.execute("UPDATE mail_convs SET turns=2 WHERE id=?", (cid,))
        c.commit()
    r = mail_driver.ai_reply(cid)
    assert r["ok"] is False and "上限" in r["error"]


def test_manual_reply_is_not_counted_as_ai_turn(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("人工回 [WB]", "在吗")
    mail_driver.ingest()
    sent = _fake_all(monkeypatch)
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%人工回%'").fetchone()[0]
    r = mail_driver.reply(cid, "在的，稍等。", by_ai=False)
    assert r["ok"] is True and sent
    with get_conn() as c:
        turns = c.execute("SELECT turns FROM mail_convs WHERE id=?", (cid,)).fetchone()[0]
    assert turns == 0


def test_reply_failure_still_recorded(monkeypatch):
    """发不出去也要在「已发送」留痕：否则用户以为发了，其实什么都没有。"""
    from app import mail_api, mail_driver
    _acct()
    _msg("发不出 [WB]", "x")

    def boom(*a, **kw):
        raise RuntimeError("SMTP 拒收")

    monkeypatch.setattr(mail_api, "_smtp_send", boom)
    mail_driver.ingest()
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%发不出%'").fetchone()[0]
    r = mail_driver.reply(cid, "文字", by_ai=False)
    assert r["ok"] is False and "SMTP" in r["error"]
    with get_conn() as c:
        n = c.execute("SELECT COUNT(*) FROM mail_conv_msgs WHERE conv_id=? AND direction='out'",
                      (cid,)).fetchone()[0]
    assert n == 1


# ---------------------------------------------------------------- 批量
def test_run_once_enabled_and_replies_only_when_last_is_incoming(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("待回 [WB]", "请回")
    _msg("别人的私信", "周末吃饭")
    mail_driver.ingest()
    _cfg(allow_mode="tag")
    sent = _fake_all(monkeypatch)
    r = mail_driver.run_once(limit=5)
    assert r["ok"] and r["cfg_enabled"] is True
    assert any(x["ok"] for x in r["replied"])
    # 不带标记的私信一封都不许被回（库里可能还有别的测试留下的可驱动会话，所以只查这一封）
    assert not any("私信" in s["subject"] for s in sent)
    assert any("未带" in (x.get("why") or "") for x in r["skipped"])


def test_run_once_skips_when_last_is_ours(monkeypatch):
    from app import mail_driver
    _acct()
    _msg("已回过 [WB]", "来信")
    mail_driver.ingest()
    _cfg(allow_mode="tag")
    _fake_all(monkeypatch)
    with get_conn() as c:
        cid = c.execute("SELECT id FROM mail_convs WHERE subject LIKE '%已回过%'").fetchone()[0]
    mail_driver.reply(cid, "我已经回了", by_ai=False)
    r = mail_driver.run_once(limit=5)
    assert not any(x["id"] == cid for x in r["replied"])


def test_run_once_reports_when_disabled():
    from app import mail_driver
    _cfg(enabled=False)
    r = mail_driver.run_once()
    assert r["cfg_enabled"] is False and "未开启" in r.get("note", "")


# ---------------------------------------------------------------- 接口
def test_api_driver_cfg_roundtrip(client):
    r = client.post("/api/mail/driver", json={"enabled": True, "allow_mode": "whitelist",
                                              "allow_list": "a@b.com, c@d.com"})
    assert r.status_code == 200
    cfg = r.json()["cfg"]
    assert cfg["enabled"] is True and cfg["allow_list"] == ["a@b.com", "c@d.com"]
    g = client.get("/api/mail/driver").json()["cfg"]
    assert g["allow_mode"] == "whitelist"


def test_api_conv_list_and_detail(client):
    _acct()
    _msg("接口 [WB]", "正文", mid="<api-1@example.com>")
    client.post("/api/mail/conv/ingest")
    lst = client.get("/api/mail/conv/list").json()
    assert lst["items"], lst
    cid = [x for x in lst["items"] if "接口" in (x["subject"] or "")][0]["id"]
    d = client.get(f"/api/mail/conv/{cid}").json()
    assert d["ok"] is True and d["messages"] and d["messages"][0]["body_text"] == "正文"


def test_api_ai_reply_end_to_end(client, monkeypatch):
    """走 HTTP 全链路：POST /conv/{id}/ai → 生成 → 假 SMTP → 落已发送 → 详情里多一封我方信。"""
    _acct()
    _msg("接口要回 [WB]", "请给个交期")
    client.post("/api/mail/conv/ingest")
    _cfg(allow_mode="tag", signature="")
    sent = _fake_all(monkeypatch, answer="交期 5 个工作日。")
    cid = [x for x in client.get("/api/mail/conv/list").json()["items"]
           if "接口要回" in (x["subject"] or "")][0]["id"]
    r = client.post(f"/api/mail/conv/{cid}/ai").json()
    assert r["ok"] is True, r
    assert sent and sent[0]["body"].startswith("交期 5 个工作日")
    d = client.get(f"/api/mail/conv/{cid}").json()
    assert len([m for m in d["messages"] if m["direction"] == "out"]) == 1
    assert d["turns"] == 1 and d["status"] == "answered"


def test_api_static_paths_not_parsed_as_conv_id(client):
    """/api/mail/conv/list 不能被当成 conv_id=int 解析掉（否则 422）。"""
    assert client.get("/api/mail/conv/list").status_code == 200
    assert client.post("/api/mail/conv/run").status_code == 200


def test_api_reply_requires_text(client):
    _acct()
    _msg("空回复 [WB]", "x")
    client.post("/api/mail/conv/ingest")
    cid = client.get("/api/mail/conv/list").json()["items"][0]["id"]
    r = client.post(f"/api/mail/conv/{cid}/reply", json={"text": "  "})
    assert r.json()["ok"] is False


def test_ui_prefs_landing(client):
    r = client.post("/api/ui/prefs", json={"landing": "mailchat"})
    assert r.json()["ok"] is True
    assert client.get("/api/ui/prefs").json()["landing"] == "mailchat"
    assert client.post("/api/ui/prefs", json={"landing": "nope"}).json()["ok"] is False


def test_pages_and_nav_exist():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "hud"
    chat = (root / "mailchat.html").read_text(encoding="utf-8")
    assert "邮箱对话" in chat and "/api/mail/conv/list" in chat
    nav = (root / "nav.js").read_text(encoding="utf-8")
    assert "mailchat.html" in nav
    settings = (root / "settings.html").read_text(encoding="utf-8")
    assert "邮箱驱动对话" in settings and "添加一个邮箱账号" in settings and 'id="landing"' in settings
