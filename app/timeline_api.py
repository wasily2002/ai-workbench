from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/timeline")
def timeline(type: str = None, limit: int = 100):
    with get_conn() as conn:
        sql = "SELECT * FROM events WHERE 1=1"; params = []
        if type: sql += " AND type=?"; params.append(type)
        sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
