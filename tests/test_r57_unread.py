"""R57：撤回、未读红点、@ 我（「不丢消息」的三件小事）。

IM 里最容易被忽略、但一缺就露馅的部分：消息发错了要能收回，别人发的没看要有红点，
有人点你名要能一眼看见。三条都在服务端算，页面只负责画。
"""

from __future__ import annotations

import time

import pytest

from app import group_bus, group_chat
from app.db import get_conn


def _g(client, name="撤回群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _human(g):
    return next(m for m in g["members"] if m["kind"] == "human")


def _age_message(gid: int, mid: int, seconds: int) -> None:
    """把消息的创建时间往前挪，用来模拟「已经过了 2 分钟」。"""
    from datetime import datetime, timedelta, timezone
    t = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute("UPDATE group_messages SET created_at=? WHERE id=?", (t, mid))
        conn.commit()


def test_revoke_own_message_in_window(client):
    g = _g(client)
    gid = g["group"]["id"]
    m = client.post(f"/api/group/groups/{gid}/messages", json={"text": "发错了"}).json()["message"]
    r = client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={}).json()
    assert r["ok"] and r["message_id"] == m["id"]

    detail = client.get(f"/api/group/groups/{gid}").json()
    row = next(x for x in detail["messages"] if x["id"] == m["id"])
    assert row["revoked_at"], "撤回要留痕：不是删除，是标记"
    # 再撤一次是幂等的
    assert client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={}).json()["already"] is True


def test_revoke_too_late_for_normal_member(client):
    g = _g(client, "超时群")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小张", "kind": "human"}).json()
    plain = next(m for m in r["members"] if m["name"] == "小张")
    m = client.post(f"/api/group/groups/{gid}/messages",
                    json={"text": "十分钟前的话", "as_member": plain["id"]}).json()["message"]
    _age_message(gid, m["id"], 600)
    assert client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke",
                       json={"as_member": plain["id"]}).status_code == 409

def test_owner_can_revoke_others_recent_message(client):
    g = _g(client, "群主撤回")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小李", "kind": "human"}).json()
    other = next(m for m in r["members"] if m["name"] == "小李")
    m = client.post(f"/api/group/groups/{gid}/messages",
                    json={"text": "小李说的话", "as_member": other["id"]}).json()["message"]
    out = client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={}).json()
    assert out["ok"] and out["by"] != other["id"], "撤回人记的是群主，不是作者"


def test_non_admin_cannot_revoke_others(client):
    g = _g(client, "越权群")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小李", "kind": "human"}).json()
    other = next(m for m in r["members"] if m["name"] == "小李")
    r2 = client.post(f"/api/group/groups/{gid}/members", json={"name": "小张", "kind": "human"}).json()
    plain = next(m for m in r2["members"] if m["name"] == "小张")
    m = client.post(f"/api/group/groups/{gid}/messages",
                    json={"text": "小李说的话", "as_member": other["id"]}).json()["message"]
    # 普通成员撤别人的话：403；撤自己的：可以
    assert client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke",
                       json={"as_member": plain["id"]}).status_code == 403
    mine = client.post(f"/api/group/groups/{gid}/messages",
                       json={"text": "小张自己的话", "as_member": plain["id"]}).json()["message"]
    assert client.post(f"/api/group/groups/{gid}/messages/{mine['id']}/revoke",
                       json={"as_member": plain["id"]}).status_code == 200


def test_revoked_message_not_in_ai_context(client):
    g = _g(client, "上下文群")
    gid = g["group"]["id"]
    m = client.post(f"/api/group/groups/{gid}/messages", json={"text": "作废的话"}).json()["message"]
    client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={})
    ctx = group_chat._context(gid)
    assert all("作废的话" not in (c["content"] or "") for c in ctx), "撤回了就别再喂给 AI"


def test_unread_counts_only_others_messages(client):
    g = _g(client, "未读群")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小李", "kind": "human"}).json()
    other = next(m for m in r["members"] if m["name"] == "小李")
    client.post(f"/api/group/groups/{gid}/read", json={"last_id": 0})
    client.post(f"/api/group/groups/{gid}/messages", json={"text": "第一条", "as_member": other["id"]})
    client.post(f"/api/group/groups/{gid}/messages", json={"text": "第二条", "as_member": other["id"]})
    u = client.get(f"/api/group/groups/{gid}/unread").json()
    assert u["unread"] == 2 and u["at_me"] == 0

    # 自己发的不算未读
    client.post(f"/api/group/groups/{gid}/messages", json={"text": "我说的"})
    assert client.get(f"/api/group/groups/{gid}/unread").json()["unread"] == 2

    # 撤回的不算未读
    m = client.post(f"/api/group/groups/{gid}/messages",
                    json={"text": "发错", "as_member": other["id"]}).json()["message"]
    client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={})
    assert client.get(f"/api/group/groups/{gid}/unread").json()["unread"] == 2

def test_at_me_flagged_separately(client):
    g = _g(client, "点我名")
    gid = g["group"]["id"]
    me = _human(g)
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小李", "kind": "human"}).json()
    other = next(m for m in r["members"] if m["name"] == "小李")
    client.post(f"/api/group/groups/{gid}/read", json={"last_id": 0})
    client.post(f"/api/group/groups/{gid}/messages",
                json={"text": f"@{me['name']} 看一下", "as_member": other["id"]})
    u = client.get(f"/api/group/groups/{gid}/unread").json()
    assert u["unread"] == 1 and u["at_me"] == 1

def test_read_marker_never_goes_backwards(client):
    g = _g(client, "已读群")
    gid = g["group"]["id"]
    client.post(f"/api/group/groups/{gid}/messages", json={"text": "1"})
    m2 = client.post(f"/api/group/groups/{gid}/messages", json={"text": "2"}).json()["message"]
    client.post(f"/api/group/groups/{gid}/read", json={"last_id": m2["id"]})
    client.post(f"/api/group/groups/{gid}/read", json={"last_id": 1})
    assert client.get(f"/api/group/groups/{gid}/unread").json()["unread"] == 0


def test_group_list_has_unread_and_at(client):
    g = _g(client, "列表红点")
    gid = g["group"]["id"]
    me = _human(g)
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": "小李", "kind": "human"}).json()
    other = next(m for m in r["members"] if m["name"] == "小李")
    client.post(f"/api/group/groups/{gid}/read", json={"last_id": 0})
    client.post(f"/api/group/groups/{gid}/messages",
                json={"text": f"@{me['name']} 在吗", "as_member": other["id"]})
    row = next(x for x in client.get("/api/group/groups").json()["groups"] if x["id"] == gid)
    assert row["unread"] == 1 and row["at_me"] == 1

def test_revoke_is_broadcast(client):
    g = _g(client, "撤回广播")
    gid = g["group"]["id"]
    m = client.post(f"/api/group/groups/{gid}/messages", json={"text": "等我撤回"}).json()["message"]
    q = group_bus.subscribe(gid)
    try:
        client.post(f"/api/group/groups/{gid}/messages/{m['id']}/revoke", json={})
        ev = q.get(timeout=3)
        assert ev["type"] == "message" and ev["message"]["revoked_at"]
    finally:
        group_bus.unsubscribe(gid, q)


def test_ui_has_unread_and_revoke_bits():
    html = open("hud/group.html", encoding="utf-8").read()
    for bit in ("badge", "data-rev", "revoked", "/read", "markRead", "at_me"):
        assert bit in html, f"群聊页面缺 {bit}"




