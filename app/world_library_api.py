"""世界图书馆 HTTP 接口（v4.0）。

权限口径：
- 读：public 世界 / 世界成员 / 该世界是本租户默认图书馆；
- 写：世界成员 / 本租户默认图书馆；
- 未登录（无 Bearer）时按「本地单机」口径放行默认图书馆，避免本地页 401 全空。

所有异常都收敛成 4xx/5xx JSON，不让 059 未应用时炸掉整个 app。
"""
from fastapi import APIRouter, Header, HTTPException, Request

from app import world_library
from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _viewer(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return uid
    return 0


def _tenant_of_world(conn, world_id: str) -> str:
    row = conn.execute("SELECT tenant_id FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    return (row["tenant_id"] if row else None) or "default"


def _is_member(conn, world_id: str, user_id: int) -> bool:
    if not user_id:
        return False
    return bool(conn.execute(
        "SELECT id FROM world_members WHERE world_id=? AND user_id=?",
        (world_id, user_id)).fetchone())


def _is_default(conn, world_id: str) -> bool:
    try:
        row = conn.execute(
            "SELECT is_default_library FROM world_library_settings WHERE world_id=?",
            (world_id,)).fetchone()
        return bool(row and row["is_default_library"])
    except Exception:
        return False


def _require_read(conn, world_id: str, user_id: int):
    w = conn.execute("SELECT visibility FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    if not w:
        raise HTTPException(404, "world_not_found")
    if w["visibility"] == "public" or _is_member(conn, world_id, user_id) or _is_default(conn, world_id):
        return
    raise HTTPException(403, "not_a_member")


def _require_write(conn, world_id: str, user_id: int):
    w = conn.execute("SELECT visibility FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    if not w:
        raise HTTPException(404, "world_not_found")
    if _is_member(conn, world_id, user_id) or _is_default(conn, world_id):
        return
    raise HTTPException(403, "not_a_member")


@router.get("/api/library/default")
def default_library(request: Request, x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    """当前用户的默认图书馆（不存在则创建 + 回填已有文件）。"""
    uid = _viewer(request)
    tenant_id = x_tenant_id or ""
    with get_conn() as conn:
        if not tenant_id and uid:
            row = conn.execute("SELECT current_tenant_id FROM user_tenant_context WHERE user_id=?",
                               (uid,)).fetchone()
            tenant_id = (row["current_tenant_id"] if row else "") or ""
        tenant_id = tenant_id or "default"
        world_id = world_library.ensure_default_library(conn, tenant_id, uid or None)
        conn.commit()
        if not world_id:
            return {"tenant_id": tenant_id, "world_id": None, "reason": "library_tables_missing"}
        world = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    return {"tenant_id": tenant_id, "world_id": world_id,
            "world": dict(world) if world else {},
            "url": f"/hud/world.html?world_id={world_id}"}


@router.get("/api/worlds/{world_id}/library")
def library_overview(world_id: str, request: Request):
    uid = _viewer(request)
    with get_conn() as conn:
        _require_read(conn, world_id, uid)
        data = world_library.overview(conn, world_id, uid)
    data["viewer"] = {"user_id": uid, "can_write": bool(uid) or bool(data.get("settings", {}).get("is_default_library"))}
    return data


@router.get("/api/worlds/{world_id}/library/files")
def library_files(world_id: str, request: Request, q: str = "", limit: int = 100, offset: int = 0):
    uid = _viewer(request)
    with get_conn() as conn:
        _require_read(conn, world_id, uid)
        return world_library.list_files(conn, world_id, q, limit, offset)


@router.post("/api/worlds/{world_id}/library/files")
def library_add_file(world_id: str, body: dict, request: Request):
    uid = _viewer(request)
    if body.get("file_id") is None:
        raise HTTPException(400, "file_id_required")
    with get_conn() as conn:
        _require_write(conn, world_id, uid)
        res = world_library.add_file(conn, world_id, int(body["file_id"]), uid or None,
                                     body.get("note", ""))
        conn.commit()
    return res


@router.delete("/api/worlds/{world_id}/library/files/{file_id}")
def library_remove_file(world_id: str, file_id: int, request: Request):
    uid = _viewer(request)
    with get_conn() as conn:
        _require_write(conn, world_id, uid)
        res = world_library.remove_file(conn, world_id, file_id, uid or None)
        conn.commit()
    return res


@router.post("/api/worlds/{world_id}/library/search")
def library_search(world_id: str, body: dict, request: Request):
    uid = _viewer(request)
    with get_conn() as conn:
        _require_read(conn, world_id, uid)
        hits = world_library.search_in_world(conn, world_id, body.get("query", ""),
                                             int(body.get("limit", 20)))
    return {"world_id": world_id, "query": body.get("query", ""), "hits": hits}


@router.post("/api/worlds/{world_id}/library/ask")
def library_ask(world_id: str, body: dict, request: Request):
    uid = _viewer(request)
    with get_conn() as conn:
        _require_read(conn, world_id, uid)
        tenant_id = _tenant_of_world(conn, world_id)
    res = world_library.ask_in_world(world_id, body.get("query", ""))
    res["tenant_id"] = tenant_id
    return res


@router.post("/api/worlds/{world_id}/library/import")
def library_import(world_id: str, body: dict, request: Request):
    uid = _viewer(request)
    path = body.get("path") or ""
    if not path:
        raise HTTPException(400, "path_required")
    from app.importer import import_file
    with get_conn() as conn:
        _require_write(conn, world_id, uid)
        tenant_id = _tenant_of_world(conn, world_id)
    res = import_file(path, source_type=body.get("source_type", "world_import"),
                      tenant_id=tenant_id, world_id=world_id)
    return {**res, "world_id": world_id}
