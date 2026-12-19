from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.get("/api/worlds")
def list_worlds():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT world_id, name, manifest_hash, created_at FROM worlds").fetchall()]

@router.post("/api/worlds")
def create_world(body: dict):
    import secrets, hashlib
    wid = body.get("world_id") or "w-" + secrets.token_hex(6)
    manifest = body.get("manifest_json", "{}")
    h = hashlib.sha256(manifest.encode()).hexdigest()
    with get_conn() as conn:
        conn.execute("""INSERT OR REPLACE INTO worlds(world_id, name, manifest_json, manifest_hash, entry)
                        VALUES (?,?,?,?,?)""",
                     (wid, body.get("name",""), manifest, h, body.get("entry","")))
        conn.commit()
    return {"world_id": wid, "manifest_hash": h}

@router.get("/api/worlds/{world_id}")
def get_world(world_id: str):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    return dict(r) if r else {"error": "not_found"}

@router.get("/api/universe/worlds")
def universe():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM universe_worlds ORDER BY last_seen DESC").fetchall()]
