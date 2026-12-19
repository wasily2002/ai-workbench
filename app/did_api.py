"""DID 登录接口（P6-1 / P6-2）。

路由
----
GET  /api/auth/did/challenge?did=...   取一次性挑战（did 可留空，服务端按公钥反推）
POST /api/auth/did/login               提交签名，换会话 token
GET  /api/auth/did/tenants             当前身份关联的空间（按 DID 派生，可跨节点复现）
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import audit, create_session, current_user
from app.db import get_conn
from app import did_auth

router = APIRouter()


@router.get("/api/auth/did/challenge")
def did_challenge(did: str = "", jwk: str = ""):
    """两种取法：已知 did 直接要 nonce；只有 pubkey 时由服务端算 did。"""
    if not did:
        if not jwk:
            raise HTTPException(400, "did_or_jwk_required")
        try:
            did = did_auth.did_from_jwk(json.loads(jwk))
        except (ValueError, TypeError):
            raise HTTPException(400, "invalid_jwk")
    if not did.startswith("did:wb:"):
        raise HTTPException(400, "unsupported_did_method")
    with get_conn() as conn:
        return did_auth.issue_challenge(conn, did)


@router.post("/api/auth/did/login")
def did_login(body: dict, request: Request):
    did = (body.get("did") or "").strip()
    jwk = body.get("public_key") or {}
    nonce = (body.get("nonce") or "").strip()
    sig = (body.get("signature") or "").strip()
    if not (did and nonce and sig and isinstance(jwk, dict)):
        raise HTTPException(400, "missing_fields")
    ip = request.client.host if request.client else ""

    try:
        derived = did_auth.did_from_jwk(jwk)
    except ValueError:
        raise HTTPException(400, "invalid_jwk")
    if derived != did:
        # 公钥与自称的 DID 不符：直接拒绝，不做任何写操作
        raise HTTPException(400, "did_mismatch")

    with get_conn() as conn:
        if not did_auth.consume_challenge(conn, did, nonce):
            audit(conn, 0, "did_login_bad_nonce", ip, did)
            conn.commit()
            raise HTTPException(401, "invalid_or_expired_challenge")
        if not did_auth.verify_signature(jwk, did, nonce, sig):
            audit(conn, 0, "did_login_bad_signature", ip, did)
            conn.commit()
            raise HTTPException(401, "invalid_signature")

        user_id, is_new = did_auth.ensure_user(conn, did, jwk, body.get("display_name") or "")
        tenant_id = did_auth.ensure_did_tenant(conn, user_id, did)
        conn.execute("UPDATE did_identities SET last_seen_at=datetime('now') WHERE did=?", (did,))
        token = create_session(conn, user_id, ip)
        audit(conn, user_id, "login_ok_did", ip, f"did={did} tenant={tenant_id}")
        conn.commit()
        username = conn.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()

    return {
        "token": token,
        "user_id": user_id,
        "username": username["username"] if username else "",
        "did": did,
        "tenant_id": tenant_id,
        "is_new_identity": bool(is_new),
    }


@router.get("/api/auth/did/tenants")
def did_tenants(user_id: int = Depends(current_user)):
    """当前登录身份对应哪些 DID / 空间，便于换节点时核对。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT i.did, i.display_name, t.tenant_id FROM did_identities i "
            "LEFT JOIN did_tenants t ON t.did = i.did WHERE i.user_id=?", (user_id,)).fetchall()
    return {"items": [dict(r) for r in rows]}
