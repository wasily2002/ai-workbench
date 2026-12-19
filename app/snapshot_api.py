"""合规快照与证据包 API：生成、验签、锚定、打包。"""
import hashlib
import json
import os
import zipfile

from fastapi import APIRouter, HTTPException

from app.anchor import anchor_snapshot
from app.db import get_conn, DB_PATH
from app.snapshots import verify_snapshot

router = APIRouter()
PACK_DIR = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "exports", "packs"))


@router.get("/api/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compliance_snapshots WHERE id=?", (snapshot_id,)).fetchone()
    if not row:
        raise HTTPException(404, "snapshot_not_found")
    return dict(row)


@router.get("/api/snapshots/{snapshot_id}/verify")
def api_verify(snapshot_id: int):
    return verify_snapshot(snapshot_id)


@router.post("/api/snapshots/{snapshot_id}/anchor")
def api_anchor(snapshot_id: int):
    return anchor_snapshot(snapshot_id)


@router.post("/api/compliance/packs/{order_id}/build")
def build_pack(order_id: int):
    """把订单、支付、合同、规则确认、快照、许可打成可校验的 zip 证据包。"""
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, "order_not_found")
        snap = conn.execute("SELECT * FROM compliance_snapshots WHERE order_id=? ORDER BY id DESC LIMIT 1",
                            (order_id,)).fetchone()
        contract = conn.execute("SELECT * FROM contracts WHERE order_id=? ORDER BY id DESC LIMIT 1",
                               (order_id,)).fetchone()
        rule = conn.execute("SELECT * FROM rule_acceptances WHERE order_id=? ORDER BY id DESC LIMIT 1",
                            (order_id,)).fetchone()
        payments = [dict(r) for r in conn.execute("SELECT * FROM payments WHERE order_id=?", (order_id,)).fetchall()]
        effect_lic = [dict(r) for r in conn.execute("SELECT * FROM effect_licenses WHERE order_id=?", (order_id,)).fetchall()]
        dataset_lic = [dict(r) for r in conn.execute("SELECT * FROM dataset_licenses WHERE order_id=?", (order_id,)).fetchall()]

    os.makedirs(PACK_DIR, exist_ok=True)
    zip_path = os.path.join(PACK_DIR, f"order_{order_id}.zip")
    manifest = {
        "order": dict(order), "payment": payments,
        "contract": dict(contract) if contract else None,
        "rule_acceptance": dict(rule) if rule else None,
        "snapshot": dict(snap) if snap else None,
        "effect_licenses": effect_lic, "dataset_licenses": dataset_lic,
    }
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2, default=str))
        for name, blob in (("order.json", manifest["order"]), ("contract.json", manifest["contract"]),
                           ("snapshot.json", manifest["snapshot"])):
            if blob:
                z.writestr(name, json.dumps(blob, ensure_ascii=False, indent=2, default=str))
    manifest_hash = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO compliance_packs(order_id, status, zip_path, manifest_hash)
               VALUES (?, 'built', ?, ?)""", (order_id, zip_path, manifest_hash))
        conn.commit()
    return {"pack_id": cur.lastrowid, "zip_path": zip_path, "manifest_hash": manifest_hash}


@router.get("/api/compliance/packs")
def list_packs():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM compliance_packs ORDER BY id DESC LIMIT 100").fetchall()]
