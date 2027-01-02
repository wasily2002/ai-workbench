"""租户上下文：从 `X-Tenant-Id` 或用户默认租户解析当前租户。

多对多模型（D1）：一个用户可以属于多个租户，`tenant_members` 是成员关系，
`user_tenant_context` 记默认租户；请求头 `X-Tenant-Id` 优先。

数据驻留（D4）：租户默认 `data_residency='cn'`，`ALLOW_OVERSEAS=false` 沿用既有出境门禁。
"""
import uuid

from fastapi import Depends, Header, HTTPException

from app.auth import current_user, current_user_or_local
from app.db import get_conn


def resolve_tenant(user_id: int, x_tenant_id: str = "") -> dict:
    with get_conn() as conn:
        if x_tenant_id:
            m = conn.execute(
                "SELECT role FROM tenant_members WHERE tenant_id=? AND user_id=?",
                (x_tenant_id, user_id)).fetchone()
            if not m:
                raise HTTPException(403, "not_a_member")
            return {"tenant_id": x_tenant_id, "role": m["role"]}
        row = conn.execute("SELECT current_tenant_id FROM user_tenant_context WHERE user_id=?",
                           (user_id,)).fetchone()
        if row and row["current_tenant_id"]:
            m = conn.execute(
                "SELECT role FROM tenant_members WHERE tenant_id=? AND user_id=?",
                (row["current_tenant_id"], user_id)).fetchone()
            if m:
                return {"tenant_id": row["current_tenant_id"], "role": m["role"]}
    raise HTTPException(400, "tenant_context_missing")


def current_tenant(x_tenant_id: str = Header(None, alias="X-Tenant-Id"),
                   user_id: int = Depends(current_user)) -> dict:
    return resolve_tenant(user_id, x_tenant_id or "")


def tenant_or_local(x_tenant_id: str = Header(None, alias="X-Tenant-Id"),
                    user_id: int = Depends(current_user_or_local)) -> dict:
    """R242：本机单机工作台用这个依赖。

    没登录也不该让插件市场变成空白页 —— 本机操作者第一次访问时自动拿到一个
    属于他自己的个人租户（data_residency='cn'、free 订阅，走既有 ensure_free_tenant），
    之后所有插件安装/启用/权限都记在这个租户下。局域网/公网访问仍要真登录。
    """
    try:
        ctx = resolve_tenant(user_id, x_tenant_id or "")
    except HTTPException:
        with get_conn() as conn:
            ensure_free_tenant(conn, user_id)
            conn.commit()
        ctx = resolve_tenant(user_id, x_tenant_id or "")
    ctx = dict(ctx)
    ctx["user_id"] = user_id
    return ctx


def require_role_or_local(*roles):
    def dep(ctx: dict = Depends(tenant_or_local)):
        if ctx["role"] not in roles:
            raise HTTPException(403, "insufficient_role")
        return ctx
    return dep


def require_role(*roles):
    def dep(ctx: dict = Depends(current_tenant)):
        if ctx["role"] not in roles:
            raise HTTPException(403, "insufficient_role")
        return ctx
    return dep


def ensure_free_tenant(conn, user_id: int) -> str:
    """新用户注册：创建个人租户 + 免费订阅（30 天）+ 设为默认。返回 tenant_id。"""
    existing = conn.execute(
        "SELECT current_tenant_id FROM user_tenant_context WHERE user_id=?", (user_id,)).fetchone()
    if existing and existing["current_tenant_id"]:
        return existing["current_tenant_id"]
    tenant_id = f"t_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO tenants(id, name, plan_id, data_residency) VALUES (?,?,?, 'cn')",
        (tenant_id, f"user_{user_id}_workspace", "free"))
    conn.execute("INSERT OR IGNORE INTO tenant_members(tenant_id, user_id, role) VALUES (?,?, 'owner')",
                 (tenant_id, user_id))
    conn.execute(
        "INSERT INTO user_tenant_context(user_id, current_tenant_id) VALUES (?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET current_tenant_id=excluded.current_tenant_id",
        (user_id, tenant_id))
    conn.execute(
        "INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end) "
        "VALUES (?, 'free', 'active', datetime('now'), datetime('now','+30 days'))",
        (tenant_id,))
    # v4.0：每个租户一个默认世界 = 自己的星球 = 图书馆（要点：失败不阻断注册）
    try:
        from app.world_library import ensure_default_library
        ensure_default_library(conn, tenant_id, user_id)
    except Exception:
        pass
    return tenant_id
