"""世界串流会话（P2-1）：为访客签发短时会话 token，按停留时长计费。"""
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

from app.db import get_conn

BEIJING = timezone(timedelta(hours=8))
DEFAULT_TTL_MINUTES = 60
UNIT_PRICE_PER_MINUTE = 0.02

router = APIRouter()


@router.post("/api/stream/sessions")
def create_session(body: dict):
    world_id = body.get("world_id")
    with get_conn() as conn:
        world = conn.execute("SELECT world_id, name FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if not world:
            raise HTTPException(404, "world_not_found")
        token = secrets.token_urlsafe(24)
        ttl = int(body.get("ttl_minutes", DEFAULT_TTL_MINUTES))
        expires = (datetime.now(BEIJING) + timedelta(minutes=ttl)).strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO world_sessions(world_id, token, visitor, expires_at) VALUES (?,?,?,?)",
            (world_id, token, body.get("visitor", ""), expires))
        conn.commit()
    return {"id": cur.lastrowid, "world_id": world_id, "token": token, "expires_at": expires,
            "stream_url": f"/static/universe.html?token={token}"}


@router.get("/api/stream/sessions/{token}")
def get_session(token: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM world_sessions WHERE token=?", (token,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")
    s = dict(row)
    s["active"] = not s["closed_at"] and (s["expires_at"] or "") > datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    return s


@router.post("/api/stream/sessions/{token}/close")
def close_session(token: str, body: dict | None = None):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM world_sessions WHERE token=?", (token,)).fetchone()
        if not row:
            raise HTTPException(404, "session_not_found")
        if row["closed_at"]:
            return {"token": token, "closed_at": row["closed_at"], "idempotent": True,
                    "bill": json.loads(row["bill_json"]) if row["bill_json"] else None}
        started = datetime.strptime(row["created_at"][:19], "%Y-%m-%d %H:%M:%S")
        minutes = max(1, int((datetime.now(BEIJING).replace(tzinfo=None) - started).total_seconds() // 60) + 1)
        bill = {"minutes": minutes, "unit_price": UNIT_PRICE_PER_MINUTE,
                "amount": round(minutes * UNIT_PRICE_PER_MINUTE, 4), "currency": "CNY"}
        conn.execute("UPDATE world_sessions SET closed_at=datetime('now'), bill_json=? WHERE token=?",
                     (json.dumps(bill, ensure_ascii=False), token))
        conn.commit()
    return {"token": token, "bill": bill}


@router.get("/api/stream/sessions")
def list_sessions(limit: int = 50):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, world_id, visitor, expires_at, closed_at, bill_json, created_at FROM world_sessions ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()]
