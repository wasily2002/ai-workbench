# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
import asyncio
from app.db import get_conn


def refund_payment(payment_id, reason=""):
    with get_conn() as conn:
        pay = conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        if not pay: raise ValueError("payment_not_found")
        if pay["status"] == "refunded": return {"status": "already_refunded"}
        order_id = pay["order_id"]
        conn.execute("UPDATE payments SET status='refunded', updated_at=datetime('now') WHERE id=?", (payment_id,))
        conn.execute("UPDATE orders SET status='refunded', refunded_at=datetime('now') WHERE id=?", (order_id,))
        # 撤销许可
        n = conn.execute("UPDATE effect_licenses SET status='revoked', revoked_at=datetime('now') WHERE order_id=?", (order_id,)).rowcount
        n += conn.execute("UPDATE dataset_licenses SET status='revoked', revoked_at=datetime('now') WHERE order_id=?", (order_id,)).rowcount
        # 红冲：走 invoice_doc，开真负数红字票（只改状态会出现「票面正数、账已红冲」的两本账）
        inv = conn.execute("SELECT id FROM invoices WHERE order_id=? AND status='issued' "
                           "AND (doc_type IS NULL OR doc_type='blue')", (order_id,)).fetchone()
        red = 0
        if inv:
            try:
                from app.invoice_doc import red_flush as _red_flush
                _red_flush(conn, inv["id"], reason or "退款红冲")
                red = 1
            except Exception:
                pass
        conn.execute(
            "INSERT INTO refund_log(payment_id, order_id, reason, amount, license_revoked, invoice_red_flushed) VALUES (?,?,?,?,?,?)",
            (payment_id, order_id, reason, pay["amount"], n, red))
        conn.commit()
    return {"status": "refunded", "license_revoked": bool(n), "invoice_red_flushed": bool(red)}


async def redflush_retry_task():
    while True:
        try:
            with get_conn() as conn:
                rows = conn.execute(
                    """SELECT i.id, i.order_id, r.reason FROM invoices i
                       JOIN refund_log r ON r.order_id=i.order_id
                       WHERE i.status='issued' AND (i.doc_type IS NULL OR i.doc_type='blue')
                         AND r.invoice_red_flushed=0""").fetchall()
                for r in rows:
                    try:
                        from app.invoice_doc import red_flush as _red_flush
                        _red_flush(conn, r["id"], r["reason"] or "退款红冲")
                        conn.execute("UPDATE refund_log SET invoice_red_flushed=1 WHERE order_id=?", (r["order_id"],))
                    except Exception: pass
                conn.commit()
        except Exception: pass
        await asyncio.sleep(300)
