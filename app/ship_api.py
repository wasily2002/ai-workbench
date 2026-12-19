"""星图 3D 引擎存档接口（060）。

口径与 world_library_api 一致：有 Bearer 用真实 uid，无则按本地单机 uid=0。
只存飞船进度（位置/速度/能量/船体/统计/任务），不做权限以外的校验。
"""
import json

from fastapi import APIRouter, HTTPException, Request

from app.db import get_conn

router = APIRouter()


def _uid(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        from app.auth import resolve_user
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return uid
    xid = request.headers.get("x-user-id", "")
    if xid:
        try:
            return int(xid)
        except Exception:
            pass
    return 0


def _ensure_world(conn, world_id: str):
    row = conn.execute("SELECT world_id FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    if not row:
        raise HTTPException(404, "world_not_found")


@router.get("/api/worlds/{world_id}/ship")
def get_ship(world_id: str, request: Request):
    uid = _uid(request)
    with get_conn() as conn:
        _ensure_world(conn, world_id)
        row = conn.execute("SELECT * FROM ship_state WHERE world_id=? AND user_id=?",
                           (world_id, uid)).fetchone()
    if not row:
        return {"world_id": world_id, "user_id": uid, "exists": False,
                "state": {"x": 0, "y": 0, "z": 0, "vx": 0, "vy": 0, "vz": 0,
                          "heading": 0, "energy": 100, "hull": 100,
                          "stats": {}, "missions": []}}
    d = dict(row)
    try:
        stats = json.loads(d.pop("stats_json") or "{}")
    except Exception:
        stats = {}
    try:
        missions = json.loads(d.pop("missions_json") or "[]")
    except Exception:
        missions = []
    return {"world_id": world_id, "user_id": uid, "exists": True,
            "state": {**d, "stats": stats, "missions": missions}}


@router.put("/api/worlds/{world_id}/ship")
def put_ship(world_id: str, body: dict, request: Request):
    uid = _uid(request)
    state = body.get("state", body) or {}
    def num(k, default=0.0):
        try:
            return float(state.get(k, default) or default)
        except Exception:
            return default
    def clampf(k, lo, hi, default=0.0):
        return min(hi, max(lo, num(k, default)))
    stats = state.get("stats") or {}
    missions = state.get("missions") or []
    if not isinstance(stats, dict):
        stats = {}
    if not isinstance(missions, list):
        missions = []
    with get_conn() as conn:
        _ensure_world(conn, world_id)
        conn.execute(
            """INSERT INTO ship_state(world_id, user_id, x, y, z, vx, vy, vz, heading,
                                      energy, hull, stats_json, missions_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(world_id, user_id) DO UPDATE SET
                 x=excluded.x, y=excluded.y, z=excluded.z,
                 vx=excluded.vx, vy=excluded.vy, vz=excluded.vz,
                 heading=excluded.heading, energy=excluded.energy, hull=excluded.hull,
                 stats_json=excluded.stats_json, missions_json=excluded.missions_json,
                 updated_at=datetime('now')""",
            (world_id, uid,
             clampf("x", -1e6, 1e6), clampf("y", -1e6, 1e6), clampf("z", -1e6, 1e6),
             clampf("vx", -2000, 2000), clampf("vy", -2000, 2000), clampf("vz", -2000, 2000),
             clampf("heading", -7, 7),
             clampf("energy", 0, 100, 100), clampf("hull", 0, 100, 100),
             json.dumps(stats, ensure_ascii=False), json.dumps(missions, ensure_ascii=False)))
        conn.commit()
    return {"world_id": world_id, "user_id": uid, "saved": True,
            "updated_at": datetime_now()}


def datetime_now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
