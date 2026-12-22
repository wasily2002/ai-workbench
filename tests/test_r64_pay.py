"""R64-1 真实支付接入层：下单 / 验签 / 幂等 / 退款 / 流水 / 对账。"""

import hashlib
import hmac
import json
import os

import pytest


def _g(client):
    return client.post("/api/group/groups", json={"name": "付款群", "topic": "钱"}).json()


def _wallet(client, gid):
    return client.get(f"/api/group/groups/{gid}/wallet").json()


def test_topup_creates_order_without_touching_balance(client):
    g = _g(client)
    gid = g["group"]["id"]
    w = _wallet(client, gid)
    r = client.post("/api/pay/topup",
                    json={"group_id": gid, "member_id": w["member_id"], "cents": 30000}).json()
    assert r["order_no"].startswith("WB") and r["status"] == "created"
    assert _wallet(client, gid)["balance_cents"] == w["balance_cents"]
    o = client.get(f"/api/pay/orders/{r['order_no']}").json()
    assert o["status"] == "created" and o["amount_cents"] == 30000


def test_notify_requires_valid_signature(client):
    g = _g(client)
    gid = g["group"]["id"]
    mid = _wallet(client, gid)["member_id"]
    no = client.post("/api/pay/topup", json={"group_id": gid, "member_id": mid, "cents": 10000}).json()["order_no"]
    body = json.dumps({"order_no": no, "status": "paid"})
    r = client.post("/api/pay/notify", content=body, headers={"X-Pay-Signature": "bogus"})
    assert r.status_code == 401
    secret = os.getenv("PAY_NOTIFY_SECRET", "dev-only-secret")
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    ok = client.post("/api/pay/notify", content=body, headers={"X-Pay-Signature": sig})
    assert ok.status_code == 200 and ok.json()["status"] == "paid"


def test_mock_pay_is_idempotent(client):
    g = _g(client)
    gid = g["group"]["id"]
    w0 = _wallet(client, gid)
    no = client.post("/api/pay/topup",
                     json={"group_id": gid, "member_id": w0["member_id"], "cents": 50000}).json()["order_no"]
    first = client.post("/api/pay/mock/pay", json={"order_no": no}).json()
    again = client.post("/api/pay/mock/pay", json={"order_no": no}).json()
    assert first["dup"] is False and again["dup"] is True
    assert _wallet(client, gid)["balance_cents"] == w0["balance_cents"] + 50000
    led = client.get(f"/api/pay/ledger?group_id={gid}").json()["ledger"]
    assert [x["reason"] for x in led].count("topup") == 1


def test_refund_and_double_refund(client):
    g = _g(client)
    gid = g["group"]["id"]
    w0 = _wallet(client, gid)
    no = client.post("/api/pay/topup",
                     json={"group_id": gid, "member_id": w0["member_id"], "cents": 20000}).json()["order_no"]
    client.post("/api/pay/mock/pay", json={"order_no": no})
    rf = client.post(f"/api/pay/orders/{no}/refund", json={"reason": "t"}).json()
    assert rf["status"] == "refunded"
    assert _wallet(client, gid)["balance_cents"] == w0["balance_cents"]
    assert client.post(f"/api/pay/orders/{no}/refund", json={}).status_code == 409


def test_refund_blocked_when_spent(client):
    g = _g(client)
    gid = g["group"]["id"]
    w0 = _wallet(client, gid)
    no = client.post("/api/pay/topup",
                     json={"group_id": gid, "member_id": w0["member_id"], "cents": 20000}).json()["order_no"]
    client.post("/api/pay/mock/pay", json={"order_no": no})
    # 把钱基本花光（发红包），退款必须被余额拦住
    rp = client.post(f"/api/group/groups/{gid}/redpackets",
                     json={"total_cents": 19000, "count": 1, "kind": "equal"}).json()
    assert rp["ok"] is True
    r = client.post(f"/api/pay/orders/{no}/refund", json={})
    assert r.status_code == 409 and r.json()["detail"] == "balance_low"


def test_amount_limits(client):
    g = _g(client)
    gid = g["group"]["id"]
    mid = _wallet(client, gid)["member_id"]
    assert client.post("/api/pay/topup",
                       json={"group_id": gid, "member_id": mid, "cents": 0}).status_code == 400
    assert client.post("/api/pay/topup",
                       json={"group_id": gid, "member_id": mid, "cents": 999999999}).status_code == 400
    assert client.post("/api/pay/topup",
                       json={"group_id": 999999, "member_id": mid, "cents": 100}).status_code == 404


def test_recon_balanced_and_ledger_covers_redpacket(client):
    g = _g(client)
    gid = g["group"]["id"]
    w = _wallet(client, gid)
    no = client.post("/api/pay/topup",
                     json={"group_id": gid, "member_id": w["member_id"], "cents": 30000}).json()["order_no"]
    client.post("/api/pay/mock/pay", json={"order_no": no})
    assert client.post(f"/api/group/groups/{gid}/redpackets",
                       json={"total_cents": 10000, "count": 1, "kind": "equal"}).status_code == 200
    rec = client.get("/api/pay/recon").json()
    assert rec["balanced"] is True and rec["diff_cents"] == 0
    assert rec["credited"]["cents"] >= 30000
    led = client.get(f"/api/pay/ledger?group_id={gid}").json()["ledger"]
    reasons = {x["reason"] for x in led}
    assert {"topup", "redpacket_send"} <= reasons


def test_group_topup_goes_through_order(client):
    g = _g(client)
    gid = g["group"]["id"]
    w0 = _wallet(client, gid)
    r = client.post(f"/api/group/groups/{gid}/wallet/topup", json={"cents": 10000}).json()
    assert r["paid"] is True and r["order_no"].startswith("WB")
    assert r["balance_cents"] == w0["balance_cents"] + 10000
    o = client.get(f"/api/pay/orders/{r['order_no']}").json()
    assert o["status"] == "paid" and o["out_trade_no"].startswith("MOCK")


def test_pay_pages_served(client):
    h = client.get("/hud/pay.html").text
    for token in ("模拟支付成功", "/api/pay/mock/pay", "/api/pay/notify", "收银台"):
        assert token in h, token
    assert "收银台" in client.get("/hud/group.html").text
