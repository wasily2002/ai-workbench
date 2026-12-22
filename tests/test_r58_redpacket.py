"""R58：群红包（钱要记得清）。

红包不是一个「卡片贴图」，是一笔要被记账的事：发出去先扣钱，抢到才进账，
过期没抢完的退回去；同一人只能抢一次；发起人不能抢自己的。
这些都在服务端用「分」算整数，页面只负责画。
"""

from __future__ import annotations

import pytest

from app import group_redpacket
from app.db import get_conn


def _g(client, name="红包群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _human(g, name=None):
    if name:
        return next(m for m in g["members"] if m["name"] == name)
    return next(m for m in g["members"] if m["kind"] == "human")


def _add(client, gid, name):
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": name, "kind": "human"}).json()
    return next(m for m in r["members"] if m["name"] == name)


def test_send_deducts_wallet_and_posts_message(client):
    g = _g(client)
    gid = g["group"]["id"]
    me = _human(g)
    before = client.get(f"/api/group/groups/{gid}/wallet").json()["balance_cents"]
    r = client.post(f"/api/group/groups/{gid}/redpackets",
                    json={"total_cents": 2000, "count": 3, "kind": "random", "blessing": "辛苦了"}).json()
    assert r["ok"] and r["rp_id"]
    assert r["balance_cents"] == before - 2000, "发红包先扣钱"

    detail = client.get(f"/api/group/groups/{gid}").json()
    msg = next(m for m in detail["messages"] if m["id"] == r["message_id"])
    assert msg["kind"] == "redpacket"
    assert msg["media"]["rp_id"] == r["rp_id"]
    assert msg["media"]["sender_mid"] == me["id"], "卡片要知道是谁发的（决定页面显不显示「去抢」）"


def test_amount_limits_and_balance(client):
    g = _g(client)
    gid = g["group"]["id"]
    # 单个红包最多 200 元
    assert client.post(f"/api/group/groups/{gid}/redpackets",
                       json={"total_cents": 20001, "count": 1}).status_code == 400
    # 每份至少 1 分
    assert client.post(f"/api/group/groups/{gid}/redpackets",
                       json={"total_cents": 5, "count": 9}).status_code == 400
    # 个数上限
    assert client.post(f"/api/group/groups/{gid}/redpackets",
                       json={"total_cents": 20000, "count": 101}).status_code == 400


def test_balance_low_refused(client):
    g = _g(client)
    gid = g["group"]["id"]
    with get_conn() as conn:
        conn.execute("UPDATE chat_members SET balance_cents=50 WHERE group_id=? AND kind='human'", (gid,))
        conn.commit()
    r = client.post(f"/api/group/groups/{gid}/redpackets", json={"total_cents": 100, "count": 1})
    assert r.status_code == 409 and "balance_low" in r.text


def test_random_claim_keeps_total(client):
    g = _g(client)
    gid = g["group"]["id"]
    a = _human(g)
    b = _add(client, gid, "小李")
    rp = client.post(f"/api/group/groups/{gid}/redpackets",
                     json={"total_cents": 1000, "count": 2, "kind": "random"}).json()
    c = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim",
                    json={"as_member": b["id"]}).json()
    assert c["cents"] >= 1
    # 自己发的不能抢
    own = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim", json={})
    assert own.status_code == 409 and "cannot_grab_own" in own.text

    st = client.get(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}").json()["state"]
    assert st["remain_cents"] == 1000 - c["cents"]
    assert st["remain_count"] == 1
    assert st["claims"][0]["member_id"] == b["id"]
    # 抢到的钱进了钱包
    w = client.get(f"/api/group/groups/{gid}/wallet?as_member={b['id']}").json()
    assert w["got_cents"] == c["cents"]


def test_claim_twice_is_idempotent(client):
    g = _g(client)
    gid = g["group"]["id"]
    b = _add(client, gid, "小李")
    rp = client.post(f"/api/group/groups/{gid}/redpackets", json={"total_cents": 300, "count": 1}).json()
    first = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim",
                        json={"as_member": b["id"]}).json()
    again = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim",
                        json={"as_member": b["id"]}).json()
    assert again.get("already") is True and again["cents"] == first["cents"]
    w = client.get(f"/api/group/groups/{gid}/wallet?as_member={b['id']}").json()
    assert w["got_cents"] == first["cents"], "抢两次不能进两次钱"


def test_equal_split(client):
    g = _g(client)
    gid = g["group"]["id"]
    people = [_add(client, gid, n) for n in ("甲", "乙", "丙")]
    rp = client.post(f"/api/group/groups/{gid}/redpackets",
                     json={"total_cents": 301, "count": 3, "kind": "equal"}).json()
    got = [client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim",
                       json={"as_member": p["id"]}).json()["cents"] for p in people]
    assert sum(got) == 301, "均分不能多一分也不能少一分"
    assert got[:2] == [101, 100] and got[2] == 100


def test_empty_after_all_claimed(client):
    g = _g(client)
    gid = g["group"]["id"]
    b = _add(client, gid, "小李")
    c = _add(client, gid, "小张")
    rp = client.post(f"/api/group/groups/{gid}/redpackets", json={"total_cents": 200, "count": 1}).json()
    client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim", json={"as_member": b["id"]})
    r = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim", json={"as_member": c["id"]})
    assert r.status_code == 409 and "redpacket_empty" in r.text


def test_expired_refunds_sender(client):
    g = _g(client)
    gid = g["group"]["id"]
    me = _human(g)
    before = client.get(f"/api/group/groups/{gid}/wallet").json()["balance_cents"]
    rp = client.post(f"/api/group/groups/{gid}/redpackets", json={"total_cents": 500, "count": 2}).json()
    with get_conn() as conn:                        # 把它挪成昨天发的
        conn.execute("UPDATE group_redpackets SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                     (rp["rp_id"],))
        conn.commit()
    st = client.get(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}").json()["state"]
    assert st["refunded"] is True and st["remain_cents"] == 0
    after = client.get(f"/api/group/groups/{gid}/wallet?as_member={me['id']}").json()["balance_cents"]
    assert after == before, "过期没抢完的钱要退回发起人（一进一出抵消）"

    b = _add(client, gid, "小李")
    r = client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim", json={"as_member": b["id"]})
    assert r.status_code == 409 and "redpacket_expired" in r.text


def test_redpacket_broadcast(client):
    g = _g(client)
    gid = g["group"]["id"]
    b = _add(client, gid, "小李")
    q = __import__("app.group_bus", fromlist=["subscribe"]).subscribe(gid)
    try:
        rp = client.post(f"/api/group/groups/{gid}/redpackets", json={"total_cents": 900, "count": 2}).json()
        ev = q.get(timeout=2)
        kinds = [ev]
        while True:                                # 先有 message，再有 redpacket 状态
            try:
                kinds.append(q.get(timeout=1))
            except Exception:
                break
        assert any(e.get("type") == "redpacket" and e.get("rp_id") == rp["rp_id"] for e in kinds)
        client.post(f"/api/group/groups/{gid}/redpackets/{rp['rp_id']}/claim",
                    json={"as_member": b["id"]})
        ev2 = q.get(timeout=2)
        assert ev2["type"] == "redpacket" and ev2["state"]["remain_count"] == 1
    finally:
        __import__("app.group_bus", fromlist=["unsubscribe"]).unsubscribe(gid, q)


def test_topup(client):
    g = _g(client)
    gid = g["group"]["id"]
    w0 = client.get(f"/api/group/groups/{gid}/wallet").json()["balance_cents"]
    r = client.post(f"/api/group/groups/{gid}/wallet/topup", json={"cents": 50000}).json()
    assert r["balance_cents"] == w0 + 50000


def test_unknown_redpacket_404(client):
    g = _g(client)
    gid = g["group"]["id"]
    assert client.get(f"/api/group/groups/{gid}/redpackets/99999").status_code == 404


def test_ui_has_redpacket(client):
    html = client.get("/hud/group.html").text
    for token in ("pickRp", "dlgRp", "dlgRpView", "rpCard", "data-rp", "红包"):
        assert token in html, token
