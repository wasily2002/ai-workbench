from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.post("/api/effects/install")
def install(body: dict):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO effect_packages(effect_id, version, name, content_hash) VALUES (?,?,?,?)",
                           (body.get("effect_id"), body.get("version","1.0"), body.get("name",""),
                            body.get("content_hash","")))
        conn.commit()
    return {"id": cur.lastrowid}

@router.get("/api/effects/{eid}/{ver}")
def get_effect(eid: str, ver: str):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM effect_packages WHERE effect_id=? AND version=?", (eid, ver)).fetchone()
    return dict(r) if r else {"error": "not_found"}
