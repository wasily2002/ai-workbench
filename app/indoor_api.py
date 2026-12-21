"""室内空间 HTTP 面（R25）：建楼、看平面图、导航、字符地图。"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from app import indoor
from app.db import get_conn

router = APIRouter(prefix="/api/indoor", tags=["indoor"])


def _load(sid: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM indoor_scenes WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "scene_not_found")
    d = dict(row)
    d["plan"] = json.loads(d.pop("plan_json"))
    return d


@router.post("/scenes")
def create_scene(body: dict | None = None):
    """按 seed 生成一栋楼；同 seed/尺寸/层数复用已有记录（plan_digest 唯一）。"""
    b = body or {}
    plan = indoor.build_plan(width_m=b.get("width_m", 32), depth_m=b.get("depth_m", 22),
                            floors=b.get("floors", 2), seed=int(b.get("seed", 20261221)))
    name = (b.get("name") or f"办公楼 {plan['width_m']:.0f}×{plan['depth_m']:.0f} m").strip()
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM indoor_scenes WHERE plan_digest=?",
                           (plan["plan_digest"],)).fetchone()
        if row:
            sid = row["id"]
        else:
            sid = conn.execute(
                "INSERT INTO indoor_scenes(name, seed, width_m, depth_m, floors, plan_digest, plan_json) "
                "VALUES (?,?,?,?,?,?,?)",
                (name, plan["seed"], plan["width_m"], plan["depth_m"], plan["floors"],
                 plan["plan_digest"], json.dumps(plan, ensure_ascii=False))).lastrowid
            conn.commit()
    out = _load(sid)
    return {"id": out["id"], "name": out["name"], "summary": indoor.summarize(out["plan"]),
            "plan": out["plan"]}


@router.get("/scenes")
def list_scenes(limit: int = 20):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, seed, width_m, depth_m, floors, plan_digest, created_at "
            "FROM indoor_scenes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    return {"scenes": rows}


@router.get("/scenes/{sid}")
def get_scene(sid: int):
    d = _load(sid)
    return {"id": d["id"], "name": d["name"], "summary": indoor.summarize(d["plan"]),
            "plan": d["plan"]}


@router.get("/scenes/{sid}/map")
def scene_map(sid: int, floor: int = 1):
    d = _load(sid)
    return {"floor": floor, "ascii": indoor.ascii_map(d["plan"], floor)}


@router.post("/scenes/{sid}/route")
def scene_route(sid: int, body: dict):
    """body = {from:{x,z,floor?}, to:{x,z,floor?} 或 {room:"主厅", floor?}}。"""
    d = _load(sid)
    plan = d["plan"]
    start = body.get("from") or {}
    if "x" not in start or "z" not in start:
        raise HTTPException(400, "from_required")
    goal = dict(body.get("to") or {})
    if "x" not in goal or "z" not in goal:
        room_key = (goal.get("room") or "").strip()
        if not room_key:
            raise HTTPException(400, "to_required")
        floor = int(goal.get("floor") or 1)
        rooms = plan["floors_data"][floor - 1]["rooms"]
        hit = next((r for r in rooms if room_key in r["name"] or room_key in r["label"]), None)
        if not hit:
            raise HTTPException(404, "room_not_found")
        goal = {"x": hit["center"][0], "z": hit["center"][1], "floor": floor}
        goal["room"] = hit["label"]
    start.setdefault("floor", 1)
    goal.setdefault("floor", 1)
    r = indoor.route(plan, start, goal)
    return {"scene": d["id"], "from": start, "to": goal, **r}
