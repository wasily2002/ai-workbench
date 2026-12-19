# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
import secrets
from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.post("/api/commerce/orders")
def create_order(body: dict):
    otn = "OTN" + secrets.token_hex(8).upper()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO orders(order_type, ref_id, ref_version, buyer, seller, amount, currency, status, out_trade_no)
               VALUES (?,?,?,?,?,?,?, 'pending', ?)""",
            (body.get("order_type"), body.get("ref_id"), body.get("ref_version",""),
             body.get("buyer"), body.get("seller"), float(body.get("amount",0)),
             body.get("currency","CNY"), otn))
        conn.commit()
    return {"id": cur.lastrowid, "out_trade_no": otn, "status": "pending"}

@router.get("/api/orders")
def list_orders():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 100").fetchall()]

@router.get("/api/orders/{oid}")
def get_order(oid: int):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    return dict(r) if r else {"error": "not_found"}
