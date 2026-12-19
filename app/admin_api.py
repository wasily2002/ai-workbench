from fastapi import APIRouter, Depends, HTTPException

from app import tickets_sla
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


@router.get("/api/admin/tickets")
def list_tickets(status: str = None, limit: int = 100):
    with get_conn() as conn:
        sql = "SELECT * FROM tickets"; params = []
        if status:
            sql += " WHERE status=?"; params.append(status)
        sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


@router.post("/api/admin/tickets")
def create_ticket(body: dict, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO tickets(user_id, subject, body, priority) VALUES (?,?,?,?)",
            (user_id, body.get("subject", ""), body.get("body", ""), body.get("priority", "normal")))
        tid = cur.lastrowid
        sla = tickets_sla.apply_policy(conn, tid, body.get("priority", "normal"))
        conn.commit()
    return {"id": tid, "status": "open", **(sla or {})}


# —— SLA 固定路径必须在 `/{ticket_id}` 之前声明，否则 "sla" 会被当成 id 解析（422）——
@router.get("/api/admin/tickets/sla/summary")
def tickets_sla_summary():
    """只读汇总：受中间件（`WORKBENCH_API_TOKEN` / 局域网）保护，供状态页与管理台复用。
    生产必须配置 `WORKBENCH_API_TOKEN`，否则该端点在内网无鉴权——见 docs/ENV_REFERENCE.md。"""
    return tickets_sla.summary()


@router.post("/api/admin/tickets/sla/sweep")
def tickets_sla_sweep(user_id: int = Depends(require_dep("admin:ops"))):
    """手动补偿入口（需 admin）：后台任务每分钟左右跑一次，异常停机后用这个补扫。"""
    return {**tickets_sla.sweep_once(), "operator": user_id}


@router.get("/api/admin/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        if not row:
            raise HTTPException(404, "ticket_not_found")
        replies = [dict(r) for r in conn.execute(
            "SELECT id, author_id, body, is_internal, created_at FROM ticket_replies WHERE ticket_id=? ORDER BY id",
            (ticket_id,)).fetchall()]
        events = [dict(r) for r in conn.execute(
            "SELECT id, event, from_level, to_level, detail, created_at FROM ticket_events WHERE ticket_id=? ORDER BY id",
            (ticket_id,)).fetchall()]
    return {**dict(row), "sla": tickets_sla.state(row), "replies": replies, "events": events}


@router.post("/api/admin/tickets/{ticket_id}/assign")
def assign_ticket(ticket_id: int, body: dict, user_id: int = Depends(current_user)):
    assignee = int(body.get("assignee_id") or 0)
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM tickets WHERE id=?", (ticket_id,)).fetchone():
            raise HTTPException(404, "ticket_not_found")
        conn.execute("UPDATE tickets SET assignee_id=?, updated_at=datetime('now') WHERE id=?", (assignee, ticket_id))
        conn.execute(
            "INSERT INTO ticket_events(ticket_id, event, detail) VALUES (?,'assigned',?)",
            (ticket_id, f"assignee={assignee} by {user_id}"))
        conn.commit()
    return {"id": ticket_id, "assignee_id": assignee}


@router.post("/api/admin/tickets/{ticket_id}/reply")
def reply_ticket(ticket_id: int, body: dict, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM tickets WHERE id=?", (ticket_id,)).fetchone():
            raise HTTPException(404, "ticket_not_found")
        internal = bool(body.get("internal"))
        cur = conn.execute(
            "INSERT INTO ticket_replies(ticket_id, author_id, body, is_internal) VALUES (?,?,?,?)",
            (ticket_id, user_id, body.get("body", ""), 1 if internal else 0))
        conn.execute("UPDATE tickets SET last_reply_at=datetime('now'), status='pending' WHERE id=?", (ticket_id,))
        first = False if internal else tickets_sla.mark_first_response(conn, ticket_id)
        conn.commit()
    return {"id": cur.lastrowid, "first_response": first}


@router.post("/api/admin/tickets/{ticket_id}/close")
def close_ticket(ticket_id: int, body: dict | None = None, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        conn.execute("UPDATE tickets SET status='closed', assignee_id=?, closed_at=datetime('now') WHERE id=?",
                     (user_id, ticket_id))
        conn.execute("INSERT INTO ticket_events(ticket_id, event, detail) VALUES (?,'closed',?)",
                     (ticket_id, f"by {user_id}"))
        conn.commit()
    return {"id": ticket_id, "status": "closed"}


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
