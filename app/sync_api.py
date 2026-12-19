from fastapi import APIRouter, Query
from app.db import get_conn
router = APIRouter()

@router.get("/api/sync/pull")
def pull(since_id: int = Query(0)):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM sync_queue WHERE id>? ORDER BY id ASC LIMIT 100",
                                              (since_id,)).fetchall()]

@router.post("/api/sync/apply")
def apply(body: dict):
    return {"applied": len(body.get("items", []))}
