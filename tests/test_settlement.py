"""P1-1：分账提交与对账。"""
from app.db import get_conn
from app.settlement import reconcile_batch, submit_split_for_order


def test_split_submit_and_reconcile():
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status) "
                           "VALUES ('effect','demo','b','s',100,'paid')")
        order_id = cur.lastrowid
        for account, amount, role in (("seller", 80, "seller"), ("platform", 20, "platform")):
            conn.execute("INSERT INTO revenue_splits(order_id, account, amount, role) VALUES (?,?,?,?)",
                         (order_id, account, amount, role))
        conn.commit()
    resp = submit_split_for_order(order_id)
    assert resp["status"] == "submitted"
    assert len(resp["tx_ids"]) == 2
    rec = reconcile_batch(resp["batch_id"])
    assert round(rec["internal_total"], 2) == 100.0
    with get_conn() as conn:
        rows = conn.execute("SELECT settlement_status FROM revenue_splits WHERE order_id=?", (order_id,)).fetchall()
    assert all(r["settlement_status"] == "submitted" for r in rows)
