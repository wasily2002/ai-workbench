from fastapi import APIRouter, Depends, HTTPException

from app.approvals import decide, request_approval
from app.auth import current_user
from app.db import get_conn
from app.rbac import require_dep

router = APIRouter()


@router.get("/api/admin/approvals")
def list_approvals():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM approval_requests ORDER BY id DESC LIMIT 100").fetchall()]


@router.post("/api/admin/approvals")
def create_approval(body: dict, user_id: int = Depends(current_user)):
    return request_approval(body["type"], body["ref_id"], user_id)


@router.post("/api/admin/approvals/{id}/decide")
def api_decide(id: int, body: dict, user_id: int = Depends(current_user)):
    return decide(id, user_id, body.get("approve", False), body.get("comment", ""))


@router.get("/api/admin/reports")
def list_reports(status: str = None, limit: int = 100):
    with get_conn() as conn:
        sql = "SELECT * FROM reports"; params = []
        if status:
            sql += " WHERE status=?"; params.append(status)
        sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


@router.post("/api/admin/reports")
def create_report(body: dict, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO reports(target_type, target_id, reporter_id, reason) VALUES (?,?,?,?)",
            (body.get("target_type", ""), body.get("target_id", 0), user_id, body.get("reason", "")))
        conn.commit()
    return {"id": cur.lastrowid, "status": "open", "sla_hours": 48}


@router.post("/api/admin/reports/{report_id}/resolve")
def resolve_report(report_id: int, body: dict, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        conn.execute(
            """UPDATE reports SET status=?, resolution=?, resolved_by=?, resolved_at=datetime('now'), action=?
               WHERE id=?""",
            (body.get("status", "resolved"), body.get("resolution", ""), user_id,
             body.get("action", "none"), report_id))
        conn.commit()
    return {"id": report_id, "status": body.get("status", "resolved")}
