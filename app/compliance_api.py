import hashlib
import os

from fastapi import APIRouter

from app.db import get_conn

router = APIRouter()


def realname_hash(subject):
    return hashlib.sha256((subject or "").encode("utf-8")).hexdigest()


@router.get("/api/compliance/gate/order/{oid}")
def gate_order(oid: int):
    """交易门禁：未签合同 / 未实名 / 未确认规则 / 未支付，任一不满足即拦。"""
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return {"ready": False, "blockers": ["order_not_found"]}
        blockers = []
        contract = conn.execute("SELECT sign_status, contract_hash FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1",
                                (oid,)).fetchone()
        if not order["contract_hash"] and not (contract and contract["contract_hash"]):
            blockers.append("contract_missing")
        elif not contract or contract["sign_status"] != "signed":
            blockers.append("contract_unsigned")
        ra = conn.execute("SELECT id FROM rule_acceptances WHERE order_id=?", (oid,)).fetchone()
        if not ra:
            blockers.append("rule_unconfirmed")
        kyc = conn.execute(
            "SELECT id FROM realname_verifications WHERE id_hash=? AND consent_given=1",
            (realname_hash(order["buyer"]),)).fetchone()
        if not kyc:
            blockers.append("realname_unverified")
        if order["status"] != "paid":
            blockers.append("payment_unpaid")
        return {"ready": not blockers, "blockers": blockers}


@router.post("/api/compliance/packs")
def create_pack(body: dict):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO compliance_packs(order_id, status, zip_path) VALUES (?, 'created', '')",
                           (body.get("order_id"),))
        conn.commit()
    return {"id": cur.lastrowid, "status": "created"}


@router.post("/api/compliance/packs/verify")
def verify_pack(body: dict):
    """校验证据包：文件存在 + sha256 与入库 manifest_hash 一致 + manifest.json 可读。"""
    pack_id = body.get("pack_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compliance_packs WHERE id=?", (pack_id,)).fetchone()
    if not row:
        return {"valid": False, "pack_id": pack_id, "reason": "pack_not_found"}
    path = row["zip_path"]
    if not path or not os.path.exists(path):
        return {"valid": False, "pack_id": pack_id, "reason": "zip_missing"}
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if row["manifest_hash"] and digest != row["manifest_hash"]:
        return {"valid": False, "pack_id": pack_id, "reason": "hash_mismatch",
                "expected": row["manifest_hash"], "actual": digest}
    import json, zipfile
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
    except Exception as e:
        return {"valid": False, "pack_id": pack_id, "reason": f"manifest_unreadable:{e}"}
    return {"valid": True, "pack_id": pack_id, "manifest_hash": digest,
            "order_id": manifest.get("order", {}).get("id")}


@router.get("/api/compliance/dashboard")
def dashboard():
    with get_conn() as conn:
        return {
            "orders_total": conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            "orders_paid": conn.execute("SELECT COUNT(*) FROM orders WHERE status='paid'").fetchone()[0],
            "snapshots": conn.execute("SELECT COUNT(*) FROM compliance_snapshots").fetchone()[0],
            "packs": conn.execute("SELECT COUNT(*) FROM compliance_packs").fetchone()[0],
        }


@router.post("/api/esign/callback/{provider}")
def esign_callback(provider: str, body: dict):
    cid = body.get("contract_id")
    status = body.get("status", "signed")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM contracts WHERE id=?", (cid,)).fetchone():
            return {"contract_id": cid, "sign_status": None, "error": "contract_not_found"}
        conn.execute(
            "UPDATE contracts SET sign_provider=?, sign_status=?, signer_cert=?, timestamp_token=?, signed_at=datetime('now') WHERE id=?",
            (provider, status, body.get("cert", ""), body.get("ts", ""), cid))
        conn.commit()
        row = conn.execute("SELECT id, sign_status, sign_provider, signer_cert, timestamp_token FROM contracts WHERE id=?",
                           (cid,)).fetchone()
    return dict(row)
