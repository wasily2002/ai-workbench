import json
from functools import wraps
from fastapi import Header, HTTPException
from app.db import get_conn
from app.auth import resolve_user


def get_user_permissions(user_id):
    with get_conn() as conn:
        rows = conn.execute("""SELECT r.permissions FROM roles r JOIN user_roles ur ON ur.role_id=r.id
                               WHERE ur.user_id=?""", (user_id,)).fetchall()
    perms = set()
    for r in rows:
        try: perms.update(json.loads(r["permissions"]))
        except Exception: pass
    return perms


def _resolve(uid, auth):
    if uid: return uid
    if auth and auth.lower().startswith("bearer "):
        u = resolve_user(auth.split(" ", 1)[1].strip())
        if u: return u
    raise HTTPException(401, "missing_credentials")


def require(permission):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, authorization: str = Header(None), user_id: int = Header(None, alias="X-User-Id"), **kwargs):
            uid = _resolve(user_id, authorization)
            perms = get_user_permissions(uid)
            if "*" not in perms and permission not in perms:
                raise HTTPException(403, f"forbidden:{permission}")
            return fn(*args, user_id=uid, **kwargs)
        return wrapper
    return deco


def require_dep(permission):
    """FastAPI 依赖版 require：路由签名用 `uid = Depends(require_dep("finance:refund"))`。"""
    def dep(authorization: str = Header(None), user_id: int = Header(None, alias="X-User-Id")):
        uid = _resolve(user_id, authorization)
        perms = get_user_permissions(uid)
        if "*" not in perms and permission not in perms:
            raise HTTPException(403, f"forbidden:{permission}")
        return uid
    return dep

