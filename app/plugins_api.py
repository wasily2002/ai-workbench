"""插件 API（L3）：安装 / 启用 / 权限 / 审计。

权限模型：调用者必须是当前租户 owner/admin（复用 tenant.require_role）；
`X-Tenant-Id` 决定租户，缺省用用户默认租户。
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Query

from app import plugins
from app.db import get_conn
from app.tenant import tenant_or_local, require_role_or_local

router = APIRouter()

_builtins_ready = False


def _ensure(conn):
    global _builtins_ready
    if not _builtins_ready:
        plugins.ensure_builtins(conn)
        conn.commit()
        _builtins_ready = True


@router.get("/api/plugins")
def list_plugins(world_id: str = "", ctx: dict = Depends(tenant_or_local)):
    with get_conn() as conn:
        _ensure(conn)
        items = plugins.list_installed(conn, ctx["tenant_id"], world_id or None)
    return {"tenant_id": ctx["tenant_id"], "items": items, "plugins": items}


@router.get("/api/plugins/catalog")
def catalog(ctx: dict = Depends(tenant_or_local)):
    with get_conn() as conn:
        _ensure(conn)
        return {"plugins": plugins.list_catalog(conn)}


@router.post("/api/plugins/install")
def install(body: dict, ctx: dict = Depends(require_role_or_local("owner", "admin", "member"))):
    plugin_id = (body.get("plugin_id") or "").strip()
    manifest = body.get("manifest")
    if not plugin_id and not manifest:
        raise HTTPException(400, "plugin_id_required")
    with get_conn() as conn:
        _ensure(conn)
        res = plugins.install(conn, ctx["tenant_id"], plugin_id,
                              version=body.get("version"),
                              manifest=manifest,
                              source=body.get("source") or ("local" if manifest else "builtin"),
                              user_id=None)
        conn.commit()
    if not res.get("ok"):
        raise HTTPException(400, res.get("errors"))
    return res


@router.post("/api/plugins/{plugin_id}/enable")
def enable(plugin_id: str, body: dict = None,
           ctx: dict = Depends(require_role_or_local("owner", "admin", "member"))):
    body = body or {}
    with get_conn() as conn:
        _ensure(conn)
        try:
            res = plugins.enable(conn, ctx["tenant_id"], plugin_id,
                                 world_id=body.get("world_id"),
                                 config=body.get("config") or {},
                                 grant=body.get("grant") or [])
        except plugins.PermissionRequired as e:
            conn.commit()
            raise HTTPException(403, {"error": "permission_required", "missing": e.missing})
        conn.commit()
    if not res.get("ok"):
        raise HTTPException(400, res.get("errors"))
    return res


@router.post("/api/plugins/{plugin_id}/disable")
def disable(plugin_id: str, ctx: dict = Depends(require_role_or_local("owner", "admin", "member"))):
    with get_conn() as conn:
        _ensure(conn)
        res = plugins.disable(conn, ctx["tenant_id"], plugin_id)
        conn.commit()
    if not res.get("ok"):
        raise HTTPException(404, res.get("errors"))
    return res


@router.delete("/api/plugins/{plugin_id}")
def uninstall(plugin_id: str, ctx: dict = Depends(require_role_or_local("owner", "admin", "member"))):
    with get_conn() as conn:
        _ensure(conn)
        res = plugins.uninstall(conn, ctx["tenant_id"], plugin_id)
        conn.commit()
    if not res.get("ok"):
        raise HTTPException(404, res.get("errors"))
    return res


@router.post("/api/plugins/permissions/grant")
def grant_batch(body: dict, ctx: dict = Depends(require_role_or_local("owner", "admin"))):
    """v5.0 兼容：一次性授予多个权限 {plugin_id, permissions:[...]}"""
    pid = plugins.resolve_id(body.get("plugin_id"))
    perms = body.get("permissions") or ([body["permission"]] if body.get("permission") else [])
    if not pid:
        raise HTTPException(400, "plugin_id_required")
    with get_conn() as conn:
        _ensure(conn)
        for p in perms:
            try:
                plugins.grant_permission(conn, pid, p, tenant_id=ctx["tenant_id"])
            except ValueError:
                raise HTTPException(400, "unknown_permission")
        plugins.audit(conn, pid, "permissions_granted", tenant_id=ctx["tenant_id"],
                      world_id=body.get("world_id"), payload={"permissions": perms})
        conn.commit()
        return {"ok": True, "tenant_id": ctx["tenant_id"], "plugin_id": pid,
                "granted": sorted(plugins.granted_permissions(conn, pid, ctx["tenant_id"]))}


@router.get("/api/plugins/permissions/{plugin_id}")
def get_permissions(plugin_id: str, ctx: dict = Depends(tenant_or_local)):
    with get_conn() as conn:
        _ensure(conn)
        row = plugins._plugin_row(conn, plugin_id)
        if not row:
            raise HTTPException(404, "plugin_not_found")
        mf = plugins._manifest(row)
        return {
            "plugin_id": plugin_id,
            "required": mf.get("permissions") or [],
            "granted": sorted(plugins.granted_permissions(conn, plugin_id, ctx["tenant_id"])),
            "missing": plugins.missing_permissions(conn, plugin_id, mf, ctx["tenant_id"]),
        }


@router.post("/api/plugins/permissions/{plugin_id}")
def grant_permission(plugin_id: str, body: dict,
                     ctx: dict = Depends(require_role_or_local("owner", "admin"))):
    permission = (body.get("permission") or "").strip()
    if not permission:
        raise HTTPException(400, "permission_required_field")
    with get_conn() as conn:
        _ensure(conn)
        row = plugins._plugin_row(conn, plugin_id)
        if not row:
            raise HTTPException(404, "plugin_not_found")
        try:
            if body.get("grant", True):
                plugins.grant_permission(conn, plugin_id, permission, tenant_id=ctx["tenant_id"])
            else:
                conn.execute("DELETE FROM plugin_permissions "
                             "WHERE plugin_id=? AND tenant_id=? AND permission=?",
                             (plugin_id, ctx["tenant_id"], permission))
        except ValueError:
            raise HTTPException(400, "unknown_permission")
        plugins.audit(conn, plugin_id, "permission_grant" if body.get("grant", True)
                      else "permission_revoke",
                      tenant_id=ctx["tenant_id"], payload={"permission": permission})
        conn.commit()
        return {"plugin_id": plugin_id,
                "granted": sorted(plugins.granted_permissions(conn, plugin_id, ctx["tenant_id"]))}


@router.get("/api/plugins/events")
def events(plugin_id: str = Query(""), limit: int = Query(50, ge=1, le=500),
           ctx: dict = Depends(tenant_or_local)):
    sql = ("SELECT id, plugin_id, world_id, tenant_id, event_type, payload_json, ts "
           "FROM plugin_events WHERE tenant_id=?")
    args = [ctx["tenant_id"]]
    if plugin_id:
        sql += " AND plugin_id=?"
        args.append(plugin_id)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except Exception:
            payload = {}
        out.append({"id": r["id"], "plugin_id": r["plugin_id"], "world_id": r["world_id"],
                    "event_type": r["event_type"], "payload": payload, "ts": r["ts"]})
    return {"events": out}



@router.post("/api/worlds/{world_id}/tick")
def tick_world(world_id: str, ctx: dict = Depends(require_role_or_local("owner", "admin", "member"))):
    with get_conn() as conn:
        _ensure(conn)
        if not plugins._owned_world(conn, ctx["tenant_id"], world_id):
            raise HTTPException(403, "world_not_in_tenant")
    return plugins.tick_world(world_id, force=True)

@router.get("/api/plugins/clock")
def clock(world_id: str = "", ctx: dict = Depends(tenant_or_local)):
    from app.builtin_plugins import sim_clock
    with get_conn() as conn:
        wid = world_id
        if not wid:
            r = conn.execute(
                """SELECT world_id FROM world_library_settings
                   WHERE tenant_id=? AND is_default_library=1 LIMIT 1""",
                (ctx["tenant_id"],)).fetchone()
            wid = r["world_id"] if r else None
        if not wid:
            raise HTTPException(404, "world_not_found")
        return {"world_id": wid, "clock": sim_clock.summary(conn, wid)}

# ---------------------------------------------------------------- registry（P4）

@router.get("/api/plugins/registry")
def registry_list(source: str = "", ctx: dict = Depends(tenant_or_local)):
    from app import plugin_registry
    return plugin_registry.list_registry(source or None)


@router.post("/api/plugins/registry/install")
def registry_install(body: dict, ctx: dict = Depends(require_role_or_local("owner", "admin"))):
    from app import plugin_registry
    pid = body.get("plugin_id")
    if not pid:
        raise HTTPException(400, "plugin_id_required")
    with get_conn() as conn:
        _ensure(conn)
        res = plugin_registry.install_package(
            conn, ctx["tenant_id"], pid, version=body.get("version"),
            registry_source=body.get("source") or None,
            user_id=ctx.get("user_id"))
    if not res.get("ok"):
        code = res.get("error")
        status = 409 if code in ("sha256_mismatch", "signature_invalid", "signature_missing",
                                 "public_key_missing") else 400
        raise HTTPException(status, detail={"error": code, "detail": res.get("detail", "")})
    return res
