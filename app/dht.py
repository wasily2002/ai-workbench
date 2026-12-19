import hashlib, json, os, urllib.request
from app.db import get_conn

NODE_ID = hashlib.sha1((os.getenv("WORKBENCH_WORKSPACE","default")+":"+os.getenv("WORKBENCH_NODE_ID","local")).encode()).hexdigest()
NEIGHBORS = [n.strip().rstrip("/") for n in os.getenv("NEIGHBOR_NODES","").split(",") if n.strip()]


def dht_announce(world_id, manifest_hash, endpoint, ttl=3600):
    with get_conn() as conn:
        conn.execute("""INSERT INTO universe_worlds(world_id, name, manifest_hash, endpoint, last_seen)
                        VALUES (?,?,?,?,datetime('now')) ON CONFLICT(world_id) DO UPDATE SET
                        manifest_hash=excluded.manifest_hash, endpoint=excluded.endpoint, last_seen=datetime('now')""",
                     (world_id, world_id, manifest_hash, endpoint))
        conn.commit()
    return {"world_id": world_id, "node_id": NODE_ID}


def dht_lookup(world_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM universe_worlds WHERE world_id=?", (world_id,)).fetchone()
    return [dict(row)] if row else []


def dht_nearest(limit=8):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM universe_worlds ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()]


def dht_gc(ttl=3600):
    with get_conn() as conn:
        n = conn.execute("DELETE FROM universe_worlds WHERE last_seen < datetime('now', ?)", (f"-{ttl} seconds",)).rowcount
        conn.commit()
    return {"deleted": n}
