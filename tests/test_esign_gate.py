"""P0-2 电子签回调与 P0-4 交易门禁：未签 / 未实名 / 未确认规则 / 未支付 都要拦。"""
import hashlib

from app.db import get_conn


def _order(client, buyer="kyc-buyer"):
    r = client.post("/api/commerce/orders", json={"order_type": "effect", "ref_id": "demo",
                                                  "buyer": buyer, "seller": "s", "amount": "9.90"})
    return r.json()["id"]


def _verify_realname(buyer):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO realname_verifications(name_masked, id_hash, masked_id, consent_given, provider_tx_id) "
            "VALUES (?,?,?,1,?)",
            ("张*", hashlib.sha256(buyer.encode()).hexdigest(), "4401**********1234", "mock-kyc-1"))
        conn.commit()


def test_esign_callback_updates_sign_status(client):
    oid = _order(client)
    c = client.post("/api/esign/contracts", json={"order_id": oid}).json()
    assert c["ok"] is True and c["contract_id"]
    r = client.post("/api/esign/callback/ca", json={"contract_id": c["contract_id"], "status": "signed",
                                                    "cert": "CA-CERT-PEM", "ts": "TS-TOKEN-1"})
    assert r.status_code == 200
    assert r.json()["sign_status"] == "signed"
    with get_conn() as conn:
        row = conn.execute("SELECT sign_status, sign_provider, signer_cert, timestamp_token FROM contracts WHERE id=?",
                           (c["contract_id"],)).fetchone()
    assert row["sign_status"] == "signed"
    assert row["sign_provider"] == "ca"
    assert row["signer_cert"] == "CA-CERT-PEM"
    assert row["timestamp_token"] == "TS-TOKEN-1"


def test_gate_blocks_unsigned_unverified_unconfirmed(client):
    oid = _order(client, buyer="gate-blocked")
    blockers = client.get(f"/api/compliance/gate/order/{oid}").json()["blockers"]
    assert "contract_unsigned" in blockers or "contract_missing" in blockers
    assert "rule_unconfirmed" in blockers
    assert "realname_unverified" in blockers
    assert "payment_unpaid" in blockers


def test_gate_passes_when_all_conditions_met(client):
    oid = _order(client, buyer="gate-ready")
    c = client.post("/api/esign/contracts", json={"order_id": oid}).json()
    client.post("/api/esign/contracts/%d/sign" % c["contract_id"], json={"signer": "owner"})
    client.post("/api/rules/accept", json={"order_id": oid, "user_id": 1})
    _verify_realname("gate-ready")

    with get_conn() as conn:
        out_trade_no = conn.execute("SELECT out_trade_no FROM orders WHERE id=?", (oid,)).fetchone()["out_trade_no"]
        conn.execute("UPDATE orders SET status='paid', paid_at=datetime('now') WHERE id=?", (oid,))
        conn.commit()
    # 付款只需状态到位，回调细节由 test_payment_crypto 覆盖
    assert out_trade_no

    body = client.get(f"/api/compliance/gate/order/{oid}").json()
    assert body["ready"] is True, body
    assert body["blockers"] == []
