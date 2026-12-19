from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()

@router.post("/api/rules")
def create_rule(body: dict):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO platform_rules(type, version, body, status) VALUES (?,?,?,'draft')",
                           (body.get("type","platform"), body.get("version","1.0"), body.get("body","")))
        conn.commit()
    return {"id": cur.lastrowid, "status": "draft"}

@router.post("/api/rules/{rid}/publish")
def publish_rule(rid: int):
    with get_conn() as conn:
        conn.execute("UPDATE platform_rules SET status='published' WHERE id=?", (rid,)); conn.commit()
    return {"id": rid, "status": "published"}

@router.post("/api/rules/{rid}/activate")
def activate_rule(rid: int):
    with get_conn() as conn:
        conn.execute("UPDATE platform_rules SET status='effective', effective_at=datetime('now') WHERE id=?", (rid,)); conn.commit()
    return {"id": rid, "status": "effective"}

@router.get("/api/rules/active")
def active_rules():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM platform_rules WHERE status='effective' ORDER BY id DESC").fetchall()]

@router.post("/api/rules/accept")
def accept_rule(body: dict):
    order_id = body.get("order_id")
    with get_conn() as conn:
        rule = conn.execute("SELECT version FROM platform_rules WHERE status='effective' ORDER BY id DESC LIMIT 1").fetchone()
        version = rule["version"] if rule else "1.0"
        conn.execute("INSERT INTO rule_acceptances(order_id, rule_version, user_id) VALUES (?,?,?)",
                     (order_id, version, body.get("user_id")))
        conn.execute("UPDATE orders SET rule_version=? WHERE id=?", (version, order_id))
        conn.commit()
    return {"order_id": order_id, "rule_version": version, "accepted": True}
