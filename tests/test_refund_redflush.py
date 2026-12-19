"""P1-2：退款 → 许可撤销 → 发票红冲。"""
from app.db import get_conn
from app.licenses import issue_license_for_order
from app.refund import refund_payment


def test_refund_revokes_license_and_red_flushes_invoice():
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO effect_packages(effect_id, version, name) VALUES ('demo','1.0','demo')")
        cur = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                           "VALUES ('effect','demo','b','s',9.9,'paid')")
        order_id = cur.lastrowid
        p = conn.execute("INSERT INTO payments(order_id, provider, status, amount) VALUES (?,'mock','paid',9.9)",
                         (order_id,))
        payment_id = p.lastrowid
        issue_license_for_order(conn, order_id)
        conn.execute("INSERT INTO invoices(order_id, invoice_no, amount, tax, status) VALUES (?,?,9.9,0.56,'issued')",
                     (order_id, "INVTEST1"))
        conn.commit()
    r = refund_payment(payment_id, "用户申请")
    assert r["status"] == "refunded"
    assert r["license_revoked"] is True
    assert r["invoice_red_flushed"] is True
    again = refund_payment(payment_id)
    assert again["status"] == "already_refunded"
