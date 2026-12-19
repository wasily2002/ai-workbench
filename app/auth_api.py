import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.auth import (audit, create_session, current_user, hash_password, resolve_user,
                      revoke_all_sessions, revoke_session, verify_password)
from app.db import get_conn

router = APIRouter()
BEIJING = timezone(timedelta(hours=8))
RESET_TTL_MINUTES = 30


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _check_second_factor(conn, user, body):
    """登录第二因子：先 TOTP，再一次性备份码；两者都没有 / 都不对 → 401。

    备份码消费在 twofa.consume_backup_code 里做条件更新，成功后立即作废，
    并回写 audit。返回值用于区分登录方式（login_ok / login_ok_backup_code）。
    """
    import pyotp

    from app.twofa import consume_backup_code

    code = (body.get("totp") or "").strip()
    if code and pyotp.TOTP(user["totp_secret"] or "").verify(code, valid_window=1):
        return "password"
    backup = (body.get("backup_code") or "").strip()
    if backup:
        res = consume_backup_code(user["id"], backup)
        if res.get("ok"):
            audit(conn, user["id"], "backup_code_used_login", "",
                  f"remaining={res.get('remaining')}")
            return "backup_code"
        raise HTTPException(401, "invalid_backup_code")
    raise HTTPException(401, "invalid_totp")


@router.post("/api/auth/register")
def register(body: dict, request: Request):
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if len(username) < 3 or len(password) < 8:
        raise HTTPException(400, "username_or_password_too_short")
    with get_conn() as conn:
        if conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
            raise HTTPException(409, "username_exists")
        cur = conn.execute("INSERT INTO users(username, password_hash, display_name) VALUES (?,?,?)",
                           (username, hash_password(password), body.get("display_name") or username))
        uid = cur.lastrowid
        role = conn.execute("SELECT id FROM roles WHERE name='creator'").fetchone()
        if role: conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, role["id"]))
        # D3：注册即送个人租户 + 免费套餐（30 天），失败不阻断注册本身
        try:
            from app.tenant import ensure_free_tenant
            tenant_id = ensure_free_tenant(conn, uid)
        except Exception:
            tenant_id = None
        conn.commit()
    return {"user_id": uid, "username": username, "tenant_id": tenant_id}


@router.post("/api/auth/login")
def login(body: dict, request: Request):
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    ip = request.client.host if request.client else ""
    with get_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not user: raise HTTPException(401, "invalid_credentials")
        if user["locked_until"] and user["locked_until"] > datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S"):
            raise HTTPException(423, "account_locked")
        if not verify_password(password, user["password_hash"]):
            failed = (user["failed_attempts"] or 0) + 1
            locked = None
            if failed >= 5: locked = (datetime.now(BEIJING) + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                         (failed, locked, user["id"]))
            audit(conn, user["id"], "login_failed", ip)
            conn.commit()
            raise HTTPException(401, "invalid_credentials")
        method = "password"
        if user["totp_enabled"]:
            method = _check_second_factor(conn, user, body)
        token = create_session(conn, user["id"], ip)
        audit(conn, user["id"], "login_ok" if method == "password" else f"login_ok_{method}", ip)
        conn.commit()
    return {"token": token, "user_id": user["id"], "username": username}


@router.post("/api/auth/logout")
def logout(authorization: str = Header(None)):
    if authorization and authorization.lower().startswith("bearer "):
        revoke_session(authorization.split(" ", 1)[1].strip())
    return {"ok": True}


@router.get("/api/auth/me")
def me(user_id: int = Depends(current_user)):
    with get_conn() as conn:
        u = conn.execute("SELECT id, username, display_name, status FROM users WHERE id=?", (user_id,)).fetchone()
        roles = [r["name"] for r in conn.execute(
            "SELECT r.name FROM roles r JOIN user_roles ur ON ur.role_id=r.id WHERE ur.user_id=?", (user_id,)).fetchall()]
    return {"user_id": u["id"], "username": u["username"], "roles": roles}


@router.post("/api/auth/reset-request")
def reset_request(body: dict, request: Request):
    email = (body.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(400, "invalid_email")
    with get_conn() as conn:
        user = conn.execute("SELECT id FROM users WHERE lower(email)=?", (email,)).fetchone()
        if not user:
            return {"ok": True}  # 不暴露账号是否存在
        token = secrets.token_urlsafe(32)
        expires = (datetime.now(BEIJING) + timedelta(minutes=RESET_TTL_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT INTO password_resets(user_id, token_hash, expires_at) VALUES (?,?,?)",
                     (user["id"], _hash_token(token), expires))
        audit(conn, user["id"], "reset_requested", request.client.host if request.client else "")
        conn.commit()
    dev_token = token if not os.getenv("SMTP_HOST") else None
    return {"ok": True, **({"dev_token": dev_token} if dev_token else {})}


@router.post("/api/auth/reset-confirm")
def reset_confirm(body: dict):
    token = (body.get("token") or "").strip()
    password = body.get("password") or ""
    if len(password) < 8:
        raise HTTPException(400, "password_too_short")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM password_resets WHERE token_hash=?", (_hash_token(token),)).fetchone()
        if not row or row["used_at"]:
            raise HTTPException(400, "invalid_or_used_token")
        if row["expires_at"] < datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S"):
            raise HTTPException(400, "token_expired")
        conn.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                     (hash_password(password), row["user_id"]))
        conn.execute("UPDATE password_resets SET used_at=datetime('now') WHERE id=?", (row["id"],))
        conn.execute("UPDATE user_sessions SET revoked_at=datetime('now') WHERE user_id=? AND revoked_at IS NULL",
                     (row["user_id"],))
        audit(conn, row["user_id"], "password_reset")
        conn.commit()
    return {"ok": True}


@router.post("/api/auth/2fa/enroll")
def twofa_enroll(user_id: int = Depends(current_user)):
    from app.twofa import enroll
    return enroll(user_id)


@router.post("/api/auth/2fa/verify")
def twofa_verify(body: dict, user_id: int = Depends(current_user)):
    from app.twofa import verify
    return verify(user_id, body.get("code", ""))


@router.post("/api/auth/2fa/disable")
def twofa_disable(body: dict, user_id: int = Depends(current_user)):
    from app.twofa import disable
    return disable(user_id, body.get("code", ""))


@router.get("/api/auth/2fa/status")
def twofa_status(user_id: int = Depends(current_user)):
    from app import stepup
    return stepup.status(user_id)


@router.post("/api/auth/2fa/backup-codes")
def twofa_backup_codes(body: dict | None = None, user_id: int = Depends(current_user)):
    """签发 8 枚一次性备份码（明文只返回一次，旧未用码作废）。

    已开启 2FA 时要求同时给一次 TOTP——否则仅凭被窃会话就能重置第二因子。
    """
    from app import stepup
    from app.twofa import issue_backup_codes
    stepup.check_step_up(user_id, body or {})
    return issue_backup_codes(user_id)


@router.post("/api/auth/password")
def change_password(body: dict, request: Request, user_id: int = Depends(current_user)):
    """改密：校验旧密码 → 二次验证（若开启 2FA）→ 换哈希 → 吊销全部会话。"""
    from app import stepup
    old = body.get("old_password") or ""
    new = body.get("new_password") or ""
    if len(new) < 8:
        raise HTTPException(400, "password_too_short")
    if new == old:
        raise HTTPException(400, "password_unchanged")
    with get_conn() as conn:
        row = conn.execute("SELECT id, password_hash FROM users WHERE id=?", (user_id,)).fetchone()
        if not row or not verify_password(old, row["password_hash"]):
            audit(conn, user_id, "password_change_failed", request.client.host if request.client else "")
            conn.commit()
            raise HTTPException(401, "invalid_old_password")
    stepup.check_step_up(user_id, body)
    with get_conn() as conn:
        conn.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                     (hash_password(new), user_id))
        res = revoke_all_sessions(user_id, conn)
        audit(conn, user_id, "password_changed", request.client.host if request.client else "")
        conn.commit()
    return {"ok": True, "revoked_sessions": res["revoked"]}
