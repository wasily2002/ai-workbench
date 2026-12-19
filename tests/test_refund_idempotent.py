"""P1-2 退款幂等：重复退款不重复撤销/红冲，流水只记一条。"""
from app.db import get_conn
from app.licenses import issue_license_for_order
from app.refund import refund_payment


def _paid_order_with_invoice():
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO effect_packages(effect_id, version, name) VALUES ('demo','1.0','demo')")
        cur = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                           "VALUES ('effect','demo','b','s',9.9,'paid')")
        oid = cur.lastrowid
        pid = conn.execute("INSERT INTO payments(order_id, provider, status, amount) VALUES (?,'mock','paid',9.9)",
                           (oid,)).lastrowid
        issue_license_for_order(conn, oid)
        conn.execute("INSERT INTO invoices(order_id, invoice_no, amount, tax, status) VALUES (?,?,9.9,0.56,'issued')",
                     (oid, f"INVIDEM{oid}"))
        conn.commit()
    return oid, pid


def test_refund_idempotent():
    oid, pid = _paid_order_with_invoice()
    first = refund_payment(pid, "first")
    assert first == {"status": "refunded", "license_revoked": True, "invoice_red_flushed": True}

    second = refund_payment(pid, "second")
    assert second["status"] == "already_refunded"

    with get_conn() as conn:
        logs = conn.execute("SELECT COUNT(*) FROM refund_log WHERE payment_id=?", (pid,)).fetchone()[0]
        inv = conn.execute("SELECT status, red_flush_no FROM invoices WHERE order_id=?", (oid,)).fetchone()
        lic = conn.execute("SELECT status, revoked_at FROM effect_licenses WHERE order_id=?", (oid,)).fetchone()
        order = conn.execute("SELECT status, refunded_at FROM orders WHERE id=?", (oid,)).fetchone()
    assert logs == 1
    assert inv["status"] == "red_flushed"
    assert inv["red_flush_no"].startswith("RED-")
    assert lic["status"] == "revoked" and lic["revoked_at"]
    assert order["status"] == "refunded" and order["refunded_at"]
