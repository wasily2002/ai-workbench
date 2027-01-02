import hashlib, os, secrets
from datetime import datetime, timedelta, timezone
from fastapi import Header, HTTPException
from app.db import get_conn

BEIJING = timezone(timedelta(hours=8))
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "72"))
MAX_FAILED = int(os.getenv("MAX_FAILED_ATTEMPTS", "5"))
LOCK_MINUTES = int(os.getenv("LOCK_MINUTES", "15"))


def hash_password(password, salt=None):
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2$200000${salt.hex()}${dk.hex()}"


def verify_password(password, stored):
    try:
        algo, iters, salt_hex, dk_hex = stored.split("$")
        if algo != "pbkdf2": return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iters))
        return secrets.compare_digest(dk.hex(), dk_hex)
    except Exception: return False


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(conn, user_id, ip="", ua=""):
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(BEIJING) + timedelta(hours=SESSION_TTL_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("INSERT INTO user_sessions(user_id, token_hash, ip, user_agent, expires_at) VALUES (?,?,?,?,?)",
                 (user_id, _hash_token(token), ip, ua, expires))
    conn.execute("UPDATE users SET last_login_at=datetime('now'), failed_attempts=0 WHERE id=?", (user_id,))
    return token


def resolve_user(token):
    if not token: return None
    with get_conn() as conn:
        row = conn.execute(
            """SELECT s.user_id, s.expires_at, s.revoked_at, u.status FROM user_sessions s
               JOIN users u ON u.id=s.user_id WHERE s.token_hash=?""", (_hash_token(token),)).fetchone()
        if not row or row["revoked_at"]: return None
        if row["expires_at"] < datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S"): return None
        if row["status"] != "active": return None
        return row["user_id"]


def revoke_session(token):
    with get_conn() as conn:
        conn.execute("UPDATE user_sessions SET revoked_at=datetime('now') WHERE token_hash=?", (_hash_token(token),))
        conn.commit()


def revoke_all_sessions(user_id, conn=None):
    """吊销某个用户的全部会话（改密、封禁、风控时使用）。"""
    own = conn is None
    if own:
        conn = get_conn()
    try:
        n = conn.execute(
            "UPDATE user_sessions SET revoked_at=datetime('now') WHERE user_id=? AND revoked_at IS NULL",
            (user_id,)).rowcount
        if own:
            conn.commit()
    finally:
        if own:
            conn.close()
    return {"user_id": user_id, "revoked": n}


def current_user(authorization: str = Header(None), x_user_id: str = Header(None, alias="X-User-Id")):
    if authorization and authorization.lower().startswith("bearer "):
        uid = resolve_user(authorization.split(" ", 1)[1].strip())
        if uid: return uid
        raise HTTPException(401, "invalid_or_expired_token")
    if os.getenv("ALLOW_X_USER_ID", "false").lower() == "true" and x_user_id:
        try: return int(x_user_id)
        except Exception: pass
    raise HTTPException(401, "missing_credentials")


def current_user_or_local(authorization: str = Header(None), x_user_id: str = Header(None, alias="X-User-Id")):
    """R242：本机单机工作台的写接口用这个 —— 本机会话缺失时落到本机操作者。"""
    if authorization and authorization.lower().startswith("bearer "):
        uid = resolve_user(authorization.split(" ", 1)[1].strip())
        if uid: return uid
        raise HTTPException(401, "invalid_or_expired_token")
    if os.getenv("ALLOW_X_USER_ID", "false").lower() == "true" and x_user_id:
        try: return int(x_user_id)
        except Exception: pass
    from app.local_trust import local_owner_id, trust_enabled
    if trust_enabled():
        return local_owner_id()
    raise HTTPException(401, "missing_credentials")


def audit(conn, user_id, action, ip="", detail=""):
    conn.execute("INSERT INTO audit_auth(user_id, action, ip, detail) VALUES (?,?,?,?)",
                 (user_id, action, ip, detail))
