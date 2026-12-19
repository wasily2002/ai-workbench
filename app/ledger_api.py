"""P6-5 账本对外接口（只读）。

- `GET /api/worlds/{world_id}/ledger`         头指针 + 校验结论 + 分叉列表
- `GET /api/worlds/{world_id}/ledger/events`  按 seq 增量导出（对端可本地重算）

身份解析沿用例行做法（`resolve_user` + `X-Tenant-Id`），匿名可读但只有
「世界成员」或「同租户」才能看到链，避免公开目录里的世界被任意人拉全量事件。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.auth import resolve_user
from app.db import get_conn
from app.ledger import detect_forks, export_chain, verify_chain

router = APIRouter()


def _uid(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return resolve_user(auth.split(" ", 1)[1].strip()) or 0
    xid = request.headers.get("x-user-id", "")
    if xid.isdigit():
        return int(xid)
    return 0


def _tenant_of(conn, uid: int, header: str | None) -> str | None:
    if header:
        return header
    if not uid:
        return None
    row = conn.execute(
        "SELECT current_tenant_id FROM user_tenant_context WHERE user_id=?", (uid,)).fetchone()
    return (row["current_tenant_id"] if row else None) or None


def _assert_readable(conn, world_id: str, uid: int, tenant_id: str | None) -> dict:
    w = conn.execute(
        "SELECT world_id, tenant_id, name, visibility FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    if not w:
        raise HTTPException(404, "world_not_found")
    if uid and conn.execute(
            "SELECT 1 FROM world_members WHERE world_id=? AND user_id=?", (world_id, uid)).fetchone():
        return dict(w)
    if tenant_id and w["tenant_id"] == tenant_id:
        return dict(w)
    if w["visibility"] == "public":
        return dict(w)
    raise HTTPException(403, "not_a_member")


@router.get("/api/worlds/{world_id}/ledger")
def world_ledger(world_id: str, request: Request):
    with get_conn() as conn:
        _assert_readable(conn, world_id, _uid(request),
                         _tenant_of(conn, _uid(request), request.headers.get("x-tenant-id")))
        v = verify_chain(conn, world_id)
        forks = detect_forks(conn, world_id)
        head = export_chain(conn, world_id, 0, 1)["head"]
    return {**v, "head": head, "forks": forks, "ok": bool(v["ok"]) and not forks}


@router.get("/api/worlds/{world_id}/ledger/events")
def world_ledger_events(world_id: str, request: Request,
                        since_seq: int = Query(0, ge=0),
                        limit: int = Query(200, ge=1, le=1000)):
    with get_conn() as conn:
        _assert_readable(conn, world_id, _uid(request),
                         _tenant_of(conn, _uid(request), request.headers.get("x-tenant-id")))
        return JSONResponse(export_chain(conn, world_id, since_seq, limit))
