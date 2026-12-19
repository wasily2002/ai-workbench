from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/nodes")
def list_nodes():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM nodes").fetchall()]

@router.post("/api/nodes/register")
def register_node(body: dict):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO nodes(name, endpoint, role, token) VALUES (?,?,?,?)",
                           (body.get("name"), body.get("endpoint"), body.get("role","slave"), body.get("token","")))
        conn.commit()
    return {"id": cur.lastrowid}
