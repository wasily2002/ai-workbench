from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.post("/api/datasets")
def create_dataset(body: dict):
    with get_conn() as conn:
        cur = conn.execute("""INSERT INTO datasets(content_root, owner, compute_only, important_data, personal_info_included)
                              VALUES (?,?,?,?,?)""",
                           (body.get("content_root",""), body.get("owner",""),
                            1 if body.get("compute_only") else 0,
                            1 if body.get("important_data") else 0,
                            1 if body.get("personal_info_included") else 0))
        conn.commit()
    return {"id": cur.lastrowid}

@router.get("/api/datasets")
def list_datasets():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM datasets ORDER BY id DESC LIMIT 100").fetchall()]
