import hashlib
from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.post("/api/contracts/sign")
def sign_contract(body: dict):
    order_id = body.get("order_id"); text = body.get("text","contract text")
    h = hashlib.sha256(text.encode()).hexdigest()
    with get_conn() as conn:
        cur = conn.execute("""INSERT INTO contracts(order_id, text, contract_hash, sign_provider, sign_status)
                              VALUES (?,?,?,'mock','signed')""", (order_id, text, h))
        conn.execute("UPDATE orders SET contract_hash=? WHERE id=?", (h, order_id))
        conn.commit()
    return {"id": cur.lastrowid, "contract_hash": h, "sign_status": "signed"}

@router.get("/api/contracts/{cid}/verify-signature")
def verify_signature(cid: int):
    with get_conn() as conn:
        r = conn.execute("SELECT sign_status, signer_cert, timestamp_token FROM contracts WHERE id=?", (cid,)).fetchone()
    if not r: return {"valid": False}
    return {"valid": r["sign_status"] == "signed", "sign_status": r["sign_status"],
            "cert": r["signer_cert"], "ts": r["timestamp_token"]}

@router.post("/api/contracts/realname/bind")
def bind_realname(body: dict):
    return {"order_id": body.get("order_id"), "bound": True}
