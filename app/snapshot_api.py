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
    """把订单、支付、合同、规则确认、快照、许可打成可校验的 zip 证据包（含 PDF 正本）。

    R202：这里不再自己拼一份 manifest —— 历史上这里和 `compliance_api.create_pack` 各写一套，
    两份 manifest 字段不同、这一份还缺 `manifest.sha256.txt`，结果「同一订单两个包、其中一个
    通不过校验」。现在统一委托给 compliance_api（快照与许可已在它的 manifest 里）。
    """
    from app.compliance_api import create_pack
    r = create_pack({"order_id": order_id, "with_pdf": True})
    if not r.get("id"):
        raise HTTPException(404, r.get("reason") or "pack_failed")
    return {"pack_id": r["id"], "zip_path": r["zip_path"], "manifest_hash": r["manifest_hash"],
            "pdf": r.get("pdf")}


@router.get("/api/compliance/packs")
def list_packs():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM compliance_packs ORDER BY id DESC LIMIT 100").fetchall()]
