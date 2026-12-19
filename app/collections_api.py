from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/collections")
def list_collections():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM collections").fetchall()]

@router.post("/api/collections")
def create_collection(body: dict):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO collections(name, rule_json) VALUES (?,?)",
                           (body.get("name", ""), str(body.get("rule", {}))))
        conn.commit()
        return {"id": cur.lastrowid, "name": body.get("name", "")}
