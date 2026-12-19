"""P0-5：订单 → 支付 → 快照 → 验签 全链路。"""
from app.db import get_conn
from app.licenses import issue_license_for_order
from app.snapshots import create_compliance_snapshot, verify_snapshot


def _paid_order(conn, order_type="compute", ref_id="demo"):
    cur = conn.execute(
        """INSERT INTO orders(order_type, ref_id, buyer, seller, amount, currency, status, out_trade_no)
           VALUES (?,?,?,?,?, 'CNY', 'paid', ?)""",
        (order_type, ref_id, "buyer", "seller", 9.9, "OTNTEST" + str(conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM orders").fetchone()[0])))
    order_id = cur.lastrowid
    p = conn.execute("INSERT INTO payments(order_id, provider, provider_trade_no, status, amount) "
                     "VALUES (?, 'mock', ?, 'paid', 9.9)", (order_id, "TX" + str(order_id)))
    conn.commit()
    return order_id, p.lastrowid


def test_snapshot_chain_and_verify():
    with get_conn() as conn:
        order_id, payment_id = _paid_order(conn)
        lic = issue_license_for_order(conn, order_id)
        assert lic["ok"] is True
        snap = create_compliance_snapshot(conn, order_id, payment_id)
        conn.commit()
        assert snap.get("hash")
        again = create_compliance_snapshot(conn, order_id, payment_id)
        assert again.get("idempotent") is True
    result = verify_snapshot(snap["id"])
    assert result["valid"] is True
