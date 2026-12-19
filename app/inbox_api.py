from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()


@router.get("/api/inbox/list")
def list_captures(limit: int = 50):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, url, title, client_capture_id, created_at FROM captures ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()]


@router.get("/api/inbox/{capture_id}")
def get_capture(capture_id: int):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM captures WHERE id=?", (capture_id,)).fetchone()
    return dict(r) if r else {"error": "not_found"}


@router.delete("/api/inbox/{capture_id}")
def delete_capture(capture_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM captures WHERE id=?", (capture_id,))
        conn.commit()
    return {"id": capture_id, "status": "deleted"}


@router.post("/api/inbox/capture")
def capture(body: dict):
    cid = body.get("client_capture_id", "")
    with get_conn() as conn:
        if cid:
            existing = conn.execute("SELECT capture_id FROM capture_keys WHERE client_capture_id=?", (cid,)).fetchone()
            if existing: return {"capture_id": existing["capture_id"], "idempotent": True}
        cur = conn.execute("INSERT INTO captures(url, title, client_capture_id, content_md) VALUES (?,?,?,?)",
                           (body.get("url",""), body.get("title",""), cid, body.get("content_md","")))
        cap_id = cur.lastrowid
        if cid:
            conn.execute("INSERT INTO capture_keys(client_capture_id, capture_id) VALUES (?,?)", (cid, cap_id))
        conn.commit()
    return {"capture_id": cap_id}
