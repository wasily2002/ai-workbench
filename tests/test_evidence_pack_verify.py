"""P0-5 证据包：build → verify，且篡改后必须判为无效。"""
import os

from app.db import get_conn
from app.licenses import issue_license_for_order


def _paid_order(buyer="pack-buyer"):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO orders(order_type, ref_id, buyer, seller, amount, currency, status, out_trade_no) "
            "VALUES ('effect','demo',?,'s',9.9,'CNY','paid',?)",
            (buyer, "OTNPACK" + str(conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM orders").fetchone()[0])))
        oid = cur.lastrowid
        p = conn.execute("INSERT INTO payments(order_id, provider, provider_trade_no, status, amount) "
                         "VALUES (?, 'mock', ?, 'paid', 9.9)", (oid, "TXPACK" + str(oid)))
        conn.execute("INSERT INTO rule_acceptances(order_id, rule_version, user_id) VALUES (?, '1.0', 1)", (oid,))
        conn.execute("INSERT INTO contracts(order_id, text, contract_hash, sign_status, sign_provider) "
                     "VALUES (?, 'text', 'h', 'signed', 'mock')", (oid,))
        issue_license_for_order(conn, oid)
        conn.commit()
        return oid, p.lastrowid


def test_evidence_pack_verify(client):
    oid, pid = _paid_order()
    built = client.post(f"/api/compliance/packs/{oid}/build")
    assert built.status_code == 200, built.text
    pack = built.json()
    assert os.path.exists(pack["zip_path"])

    ok = client.post("/api/compliance/packs/verify", json={"pack_id": pack["pack_id"]}).json()
    assert ok["valid"] is True
    assert ok["manifest_hash"] == pack["manifest_hash"]

    # 篡改 zip → 哈希不符
    with open(pack["zip_path"], "ab") as f:
        f.write(b"tampered")
    bad = client.post("/api/compliance/packs/verify", json={"pack_id": pack["pack_id"]}).json()
    assert bad["valid"] is False
    assert bad["reason"] == "hash_mismatch"

    missing = client.post("/api/compliance/packs/verify", json={"pack_id": 999999}).json()
    assert missing["valid"] is False
    assert missing["reason"] == "pack_not_found"
