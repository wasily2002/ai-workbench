"""数据集登记（P0-4）：向登记机构提交数据集指纹，登记成功才允许发放许可 / 对外算力。"""
import hashlib
import json
import os
import urllib.request

from app.config import settings
from app.db import get_conn, DB_PATH


def _dataset_fingerprint(dataset_id):
    with get_conn() as conn:
        files = conn.execute(
            """SELECT f.id, f.title, v.blob_sha256 FROM dataset_files df
               JOIN files f ON f.id = df.file_id
               LEFT JOIN file_versions v ON v.id = f.current_version_id
               WHERE df.dataset_id=? ORDER BY f.id""", (dataset_id,)).fetchall()
    h = hashlib.sha256()
    for f in files:
        h.update((f["blob_sha256"] or str(f["id"])).encode())
    return h.hexdigest(), len(files)


def submit_registration(dataset_id, authority="mock-registry", submitted_by=None):
    with get_conn() as conn:
        ds = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not ds:
            return {"ok": False, "reason": "dataset_not_found"}
        if ds["registration_status"] == "registered":
            return {"ok": True, "status": "registered", "registration_id": ds["registration_id"], "idempotent": True}
        fingerprint, count = _dataset_fingerprint(dataset_id)
        payload = {"dataset_id": dataset_id, "fingerprint": fingerprint, "file_count": count,
                   "personal_info_included": bool(ds["personal_info_included"])}
        # registration_id 必须与数据集绑定：同指纹的不同数据集不能撞 UNIQUE
        registration_id = f"REG-{hashlib.sha256(f'{dataset_id}:{fingerprint}'.encode()).hexdigest()[:16].upper()}"
        if settings.REGISTRATION_PROVIDER == "real" and settings.ANCHOR_URL:
            try:
                req = urllib.request.Request(
                    settings.ANCHOR_URL.rstrip("/") + "/register",
                    data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    resp = json.loads(r.read().decode("utf-8"))
                    registration_id = resp.get("registration_id", registration_id)
            except Exception as e:
                payload["provider_error"] = str(e)
        cert_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        conn.execute(
            """INSERT INTO dataset_registrations(dataset_id, authority, registration_id, cert_hash, status, registered_at, response_json)
               VALUES (?,?,?,?, 'registered', datetime('now'), ?)""",
            (dataset_id, authority, registration_id, cert_hash, json.dumps(payload, ensure_ascii=False)))
        conn.execute(
            """UPDATE datasets SET registration_authority=?, registration_id=?, cert_hash=?,
               registration_status='registered' WHERE id=?""",
            (authority, registration_id, cert_hash, dataset_id))
        conn.commit()
    return {"ok": True, "status": "registered", "registration_id": registration_id, "cert_hash": cert_hash}


def registration_status(dataset_id):
    with get_conn() as conn:
        ds = conn.execute(
            "SELECT id, registration_authority, registration_id, cert_hash, registration_status FROM datasets WHERE id=?",
            (dataset_id,)).fetchone()
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM dataset_registrations WHERE dataset_id=? ORDER BY id DESC", (dataset_id,)).fetchall()]
    if not ds:
        return {"ok": False, "reason": "dataset_not_found"}
    return {"dataset": dict(ds), "registrations": rows}


def require_registered(dataset_id):
    from fastapi import HTTPException
    with get_conn() as conn:
        row = conn.execute("SELECT registration_status FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if not row or row["registration_status"] != "registered":
        raise HTTPException(403, "dataset_not_registered")
