"""AI 整理接口（P7-2）。

- `POST /api/ai/organize/analyze`  只出建议，不改任何数据
- `POST /api/ai/organize/apply`    按用户勾选的建议执行（`dry_run=true` 可预演）
- `GET  /api/ai/organize/runs`     历史记录（含查看器自动安装）
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Header, Query, Request

from app.ai_organize import analyze, apply as apply_decisions
from app.db import get_conn

router = APIRouter()


def _tenant(request: Request, header: str | None) -> str:
    if header:
        return header
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            from app.auth import resolve_user
            from app.tenant import resolve_tenant
            uid = resolve_user(auth.split(" ", 1)[1].strip())
            if uid:
                return resolve_tenant(uid).get("tenant_id") or "default"
        except Exception:
            pass
    return "default"


@router.post("/api/ai/organize/analyze")
def organize_analyze(request: Request, body: dict = Body(default={}),
                     x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    tenant = body.get("tenant_id") or _tenant(request, x_tenant_id)
    limit = int(body.get("limit") or 400)
    with get_conn() as conn:
        return analyze(conn, tenant, limit)


@router.post("/api/ai/organize/apply")
def organize_apply(request: Request, body: dict = Body(...),
                   x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    tenant = body.get("tenant_id") or _tenant(request, x_tenant_id)
    decisions = body.get("decisions") or []
    dry_run = bool(body.get("dry_run", False))
    with get_conn() as conn:
        return apply_decisions(conn, tenant, decisions, dry_run=dry_run)


@router.get("/api/ai/organize/runs")
def organize_runs(limit: int = Query(20, ge=1, le=200),
                  x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    tenant = (x_tenant_id or "").strip()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, tenant_id, world_id, mode, dry_run, issues, applied, summary_json, created_at "
            "FROM ai_organize_runs WHERE COALESCE(tenant_id,'')=? "
            "ORDER BY id DESC LIMIT ?",
            (tenant or "default", limit)).fetchall()
    import json
    out = [{**dict(r), "summary": json.loads(r["summary_json"] or "[]")} for r in rows]
    return {"runs": out, "count": len(out)}
