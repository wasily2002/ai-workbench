"""合规：交易门禁 / 证据包打包与校验 / 合规看板 / 电子签回调。

证据包口径（本期）：
- `manifest.json`：订单、合同、规则确认、实名校验、支付流水 + 生成时间；
- `manifest.sha256.txt`：`manifest.json` 字节的 sha256（包内自校验，防"改 manifest 不改哈希"）；
- `compliance_packs.manifest_hash` 存 **zip 文件** 的 sha256（防"改包体"）；
- 校验时两者都要过：zip 摘要对得上 + 包内 manifest 摘要对得上。
注意：`esign_callback` 暂留在本模块（本期不迁移，下一版挪到 esign_api.py）。
"""
import hashlib
import json
import os
import zipfile
from datetime import datetime, timezone

from fastapi import APIRouter

from app.db import DB_PATH, get_conn

router = APIRouter()

PACK_DIR = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "exports", "packs"))


def realname_hash(subject):
    return hashlib.sha256((subject or "").encode("utf-8")).hexdigest()


def _safe_rows(conn, sql, params=()):
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:
        return []


def _write_json(z, name, obj):
    z.writestr(name, json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2))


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
    """生成证据包 zip：manifest.json + manifest.sha256.txt + 分项 JSON。"""
    order_id = int(body["order_id"])
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"ok": False, "reason": "order_not_found"}
        contract = conn.execute(
            "SELECT * FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1", (order_id,)).fetchone()
        manifest = {
            "order": dict(order),
            "contract": dict(contract) if contract else None,
            "rule_acceptances": _safe_rows(conn, "SELECT * FROM rule_acceptances WHERE order_id=?", (order_id,)),
            "realname_verifications": _safe_rows(
                conn, "SELECT * FROM realname_verifications WHERE id_hash=?",
                (realname_hash(order["buyer"]),)),
            "payments": _safe_rows(conn, "SELECT * FROM payments WHERE order_id=?", (order_id,)),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
        manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

        os.makedirs(PACK_DIR, exist_ok=True)
        zip_path = os.path.join(PACK_DIR, f"pack_{order_id}_{int(datetime.now().timestamp())}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", manifest_bytes)
            z.writestr("manifest.sha256.txt", manifest_sha256)
            _write_json(z, "order.json", manifest["order"])
            _write_json(z, "contract.json", manifest["contract"] or {})
            _write_json(z, "rule_acceptances.json", manifest["rule_acceptances"])
            _write_json(z, "realname_verifications.json", manifest["realname_verifications"])
            _write_json(z, "payments.json", manifest["payments"])

        zip_sha256 = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
        cur = conn.execute(
            "INSERT INTO compliance_packs(order_id, status, zip_path, manifest_hash) VALUES (?, 'created', ?, ?)",
            (order_id, zip_path, zip_sha256))
        conn.commit()
    return {"id": cur.lastrowid, "status": "created", "zip_path": zip_path,
            "manifest_hash": zip_sha256, "manifest_sha256": manifest_sha256}


@router.post("/api/compliance/packs/verify")
def verify_pack(body: dict):
    """校验证据包：zip 摘要与入库一致 + 包内 manifest 摘要与 manifest.sha256.txt 一致。"""
    from app import metrics

    def _fail(reason: str, **extra):
        # E 阶段：失败原因计数（reason 为低基数枚举，允许 manifest_unreadable 收敛）
        key = reason.split(":", 1)[0]
        metrics.PACK_FAILURE.labels(reason=key).inc()
        return {"valid": False, "pack_id": body.get("pack_id"), "reason": reason, **extra}

    pack_id = body.get("pack_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compliance_packs WHERE id=?", (pack_id,)).fetchone()
    if not row:
        return _fail("pack_not_found")
    path = row["zip_path"]
    if not path or not os.path.exists(path):
        return _fail("zip_missing")
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if row["manifest_hash"] and digest != row["manifest_hash"]:
        return _fail("hash_mismatch", expected=row["manifest_hash"], actual=digest)
    try:
        with zipfile.ZipFile(path) as z:
            manifest_bytes = z.read("manifest.json")
            manifest = json.loads(manifest_bytes)
            inner = z.read("manifest.sha256.txt").decode().strip() if "manifest.sha256.txt" in z.namelist() else ""
    except Exception as e:
        return _fail(f"manifest_unreadable:{e}")
    actual_manifest = hashlib.sha256(manifest_bytes).hexdigest()
    if inner and inner != actual_manifest:
        return _fail("manifest_hash_mismatch", expected=inner, actual=actual_manifest)
    return {"valid": True, "pack_id": pack_id, "manifest_hash": digest,
            "manifest_sha256": actual_manifest,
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
