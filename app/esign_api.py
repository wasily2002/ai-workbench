"""电子签（P0-2）：合同文本生成、哈希、签署、验签。

ESIGN_PROVIDER=mock 时本地签名（Ed25519）并记录 timestamp_token；
接真实服务时改为 provider 调用，表结构不变。

注意：`_keypair()` 每次签名都生成新私钥，私钥不持久化——签名为 mock 语义，
只保证"文本未被篡改 + 公钥能验过"，不能用于重签审计；接真实 CA 后由服务商托管密钥。
"""
import base64
import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from app.config import settings
from app.db import get_conn

router = APIRouter()


def _keypair():
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return priv, base64.b64encode(pub).decode()


def build_contract_text(order):
    return (f"AI Workbench 资产许可协议\n"
            f"订单号：{order['out_trade_no'] or order['id']}\n"
            f"类型：{order['order_type']}  标的：{order['ref_id']}\n"
            f"买方：{order['buyer']}  卖方：{order['seller']}\n"
            f"金额：{order['amount']} {order['currency']}\n"
            f"平台规则版本：{order['rule_version'] or '1.0'}\n"
            f"生成时间：{datetime.now(timezone.utc).isoformat()}\n")


def create_contract(order_id):
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"ok": False, "reason": "order_not_found"}
        existing = conn.execute("SELECT id, contract_hash FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1",
                                (order_id,)).fetchone()
        if existing:
            return {"ok": True, "contract_id": existing["id"], "contract_hash": existing["contract_hash"],
                    "idempotent": True}
        text = build_contract_text(order)
        contract_hash = hashlib.sha256(text.encode()).hexdigest()
        cur = conn.execute("INSERT INTO contracts(order_id, text, contract_hash, sign_provider, sign_status) "
                           "VALUES (?,?,?,?, 'pending')", (order_id, text, contract_hash, settings.ESIGN_PROVIDER))
        conn.execute("UPDATE orders SET contract_hash=? WHERE id=?", (contract_hash, order_id))
        conn.commit()
    return {"ok": True, "contract_id": cur.lastrowid, "contract_hash": contract_hash}


def sign_contract(contract_id, signer="owner"):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM contracts WHERE id=?", (contract_id,)).fetchone()
        if not row:
            return {"ok": False, "reason": "contract_not_found"}
        if row["sign_status"] == "signed":
            return {"ok": True, "sign_status": "signed", "idempotent": True}
        priv, pub_b64 = _keypair()
        signature = base64.b64encode(priv.sign(row["text"].encode())).decode()
        ts_token = base64.b64encode(hashlib.sha256(
            f"{row['contract_hash']}:{datetime.now(timezone.utc).isoformat()}".encode()).digest()).decode()
        conn.execute(
            """UPDATE contracts SET sign_status='signed', signature_value=?, signer_cert=?, timestamp_token=?,
               signed_at=datetime('now'), sign_provider=? WHERE id=?""",
            (signature, pub_b64, ts_token, settings.ESIGN_PROVIDER, contract_id))
        conn.commit()
    return {"ok": True, "contract_id": contract_id, "sign_status": "signed",
            "timestamp_token": ts_token, "signer": signer}


def verify_contract(contract_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM contracts WHERE id=?", (contract_id,)).fetchone()
    if not row:
        return {"valid": False, "reason": "contract_not_found"}
    if hashlib.sha256(row["text"].encode()).hexdigest() != row["contract_hash"]:
        return {"valid": False, "reason": "hash_mismatch"}
    if not row["signature_value"]:
        return {"valid": False, "reason": "not_signed"}
    try:
        pub = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(row["signer_cert"]))
        pub.verify(base64.b64decode(row["signature_value"]), row["text"].encode())
        return {"valid": True, "sign_status": row["sign_status"], "contract_hash": row["contract_hash"]}
    except Exception as e:
        return {"valid": False, "reason": f"signature_invalid:{e}"}


@router.post("/api/esign/contracts")
def api_create(body: dict):
    return create_contract(body["order_id"])


@router.post("/api/esign/contracts/{contract_id}/sign")
def api_sign(contract_id: int, body: dict | None = None):
    return sign_contract(contract_id, (body or {}).get("signer", "owner"))


@router.get("/api/esign/contracts/{contract_id}/verify")
def api_verify(contract_id: int):
    return verify_contract(contract_id)


@router.get("/api/esign/providers")
def providers():
    return {"provider": settings.ESIGN_PROVIDER, "supported": ["mock", "real"]}
