# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
import asyncio, json
from datetime import datetime, timezone
from app.db import get_conn


def submit_split_for_order(order_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, account, amount, role FROM revenue_splits WHERE order_id=? AND settlement_status='pending'",
            (order_id,)).fetchall()
        if not rows: return {"status": "noop"}
        splits = [{"account": r["account"], "amount": str(r["amount"]), "role": r["role"]} for r in rows]
        batch_id = f"mock-batch-{order_id}"
        resp = {"batch_id": batch_id, "status": "submitted",
                "tx_ids": [f"mock-tx-{order_id}-{i}" for i in range(len(splits))]}
        conn.execute(
            """INSERT INTO settlement_batches(provider, order_id, batch_id, status, request_json, response_json)
               VALUES ('mock', ?, ?, 'submitted', ?, ?)""",
            (order_id, batch_id, json.dumps(splits), json.dumps(resp)))
        for i, r in enumerate(rows):
            conn.execute(
                """UPDATE revenue_splits SET settlement_provider='mock', settlement_batch_id=?, settlement_tx_id=?,
                    settlement_status='submitted', settled_at=datetime('now') WHERE id=?""",
                (batch_id, resp["tx_ids"][i], r["id"]))
        conn.commit()
    return resp


def reconcile_batch(batch_id):
    with get_conn() as conn:
        internal = conn.execute("SELECT COALESCE(SUM(amount), 0) AS total FROM revenue_splits WHERE settlement_batch_id=?",
                                (batch_id,)).fetchone()
        total = float(internal["total"])
        conn.execute(
            "INSERT INTO settlement_reconciliations(provider, batch_id, internal_total, provider_total, diff, status) VALUES ('mock',?,?,?,?,'pending')",
            (batch_id, total, None, None))
        conn.commit()
    return {"batch_id": batch_id, "internal_total": total, "status": "pending"}


async def settlement_reconcile_task():
    while True:
        try:
            with get_conn() as conn:
                batches = conn.execute("SELECT batch_id FROM settlement_batches WHERE status='submitted'").fetchall()
            for b in batches: reconcile_batch(b["batch_id"])
        except Exception: pass
        await asyncio.sleep(600)
