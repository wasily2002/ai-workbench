from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/tags")
def list_tags():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM tags").fetchall()]

@router.post("/api/tags")
def create_tag(body: dict):
    name = body.get("name", "").strip()
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,)); conn.commit()
        r = conn.execute("SELECT * FROM tags WHERE name=?", (name,)).fetchone()
    return dict(r) if r else {"name": name}

@router.delete("/api/tags/{name}")
def delete_tag(name: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM tags WHERE name=?", (name,)); conn.commit()
    return {"name": name, "status": "deleted"}

@router.post("/api/files/{file_id}/tags")
def tag_file(file_id: int, body: dict):
    name = body.get("tag") or body.get("name")
    with get_conn() as conn:
        r = conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
        tag_id = r["id"] if r else conn.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid
        conn.execute("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES (?,?)", (file_id, tag_id))
        conn.commit()
    return {"file_id": file_id, "tag": name}
