from fastapi import APIRouter
from app.db import get_conn
from app.esign_api import create_contract, sign_contract as esign_sign_contract, verify_contract
router = APIRouter()


@router.post("/api/contracts/sign")
def sign_contract(body: dict):
    """兼容旧路径：合同文本由订单生成，签署统一走 esign_api（Ed25519 + 验签可过）。

    旧调用方只传 order_id 即可；body.text 不再使用（合同文本必须与订单一致，
    否则合同哈希与订单哈希会对不上，门禁与证据包都会失效）。
    """
    order_id = int(body["order_id"])
    created = create_contract(order_id)
    if not created.get("ok"):
        return created
    return esign_sign_contract(created["contract_id"], body.get("signer", "owner"))


@router.get("/api/contracts/{cid}/verify-signature")
def verify_signature(cid: int):
    res = verify_contract(cid)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT sign_status, signer_cert, timestamp_token FROM contracts WHERE id=?", (cid,)).fetchone()
    if not row:
        return {"valid": False, "reason": "contract_not_found"}
    return {"valid": bool(res.get("valid")), "sign_status": row["sign_status"],
            "cert": row["signer_cert"], "ts": row["timestamp_token"], **res}


@router.post("/api/contracts/realname/bind")
def bind_realname(body: dict):
    return {"order_id": body.get("order_id"), "bound": True}
