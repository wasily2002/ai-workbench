"""室内空间 HTTP 面（R25）：建楼、看平面图、导航、字符地图。

R41 起多了一条「从宏观进来」的路：星图里点一栋楼 → `POST /from_world`
按 (世界, 楼) 生成同一栋楼的平面，并把它钉到真实经纬上。
"""

from __future__ import annotations

import json
import math

from fastapi import APIRouter, HTTPException

from app import geo, indoor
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


def _anchor_block(d: dict) -> dict | None:
    """场景的地理锚点（没锚点就是 None，前端据此决定要不要显示面包屑）。"""
    if d.get("lat") is None or d.get("lon") is None:
        return None
    out = {"lat": d["lat"], "lon": d["lon"], "text": geo.fmt_geo(d["lat"], d["lon"]),
           "anchor_name": d.get("anchor_name"), "world_id": d.get("world_id")}
    return out


def _scene_out(d: dict) -> dict:
    a = _anchor_block(d)
    return {"id": d["id"], "name": d["name"], "summary": indoor.summarize(d["plan"]),
            "plan": d["plan"], "anchor": a,
            "building": None if not d.get("building_key") else {
                "key": d["building_key"], "label": d.get("building_label"),
                "kind": d.get("building_kind"), "source": d.get("source")}}


def _world_anchor(world_id: str | None) -> dict | None:
    if not world_id:
        return geo.world_anchor(None)
    with get_conn() as conn:
        row = conn.execute("SELECT manifest_json FROM worlds WHERE world_id=?",
                           (world_id,)).fetchone()
    if not row:
        # 世界还没登记（比如他人节点上的世界，只同步了 id）：按地球量级兜底，
        # 否则「点楼进楼」在未登记世界上会拿不到经纬，面包屑直接断掉
        return geo.world_anchor(None)
    try:
        manifest = json.loads(row["manifest_json"] or "{}")
    except (ValueError, TypeError):
        manifest = {}
    return geo.world_anchor(manifest)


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
                "INSERT INTO indoor_scenes(name, seed, width_m, depth_m, floors, plan_digest, plan_json, source) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (name, plan["seed"], plan["width_m"], plan["depth_m"], plan["floors"],
                 plan["plan_digest"], json.dumps(plan, ensure_ascii=False), "manual")).lastrowid
            conn.commit()
    return _scene_out(_load(sid))


@router.post("/from_world")
def from_world(body: dict | None = None):
    """宏观 → 中观：星图里的一栋楼 → 这栋楼的室内场景（带经纬与来源楼）。

    body = {world_id?, building_key, label?, kind?, x_m?, z_m?}
    同一 (world_id, building_key) 永远复用同一栋楼（plan 由 key 派生 seed 决定）。
    """
    b = body or {}
    building_key = str(b.get("building_key") or "b0").strip()[:80] or "b0"
    label = str(b.get("label") or "").strip()[:60]
    kind = str(b.get("kind") or "tower").strip()
    world_id = (b.get("world_id") or None)
    if world_id is not None:
        world_id = str(world_id).strip()[:80]

    try:
        x_m = float(b.get("x_m")) if b.get("x_m") is not None else None
        z_m = float(b.get("z_m")) if b.get("z_m") is not None else None
    except (TypeError, ValueError):
        raise HTTPException(400, "bad_offset")

    anchor = _world_anchor(world_id)
    lat = lon = None
    geo_info = None
    if anchor and x_m is not None and z_m is not None:
        p = geo.offset_to_geo(anchor["lat"], anchor["lon"], x_m, z_m, anchor.get("radius_km"))
        lat, lon = p["lat"], p["lon"]
        off = geo.geo_to_offset(anchor["lat"], anchor["lon"], lat, lon, anchor.get("radius_km"))
        geo_info = {**off, "text": geo.fmt_geo(lat, lon), "bearing_text": geo.fmt_bearing(off["bearing_deg"]),
                    "anchor_name": anchor.get("name"), "anchor_lat": anchor["lat"], "anchor_lon": anchor["lon"]}

    plan, meta = indoor.plan_for_building(world_id or "local", building_key, label, kind,
                                          b.get("width_m"), b.get("depth_m"), b.get("floors"))
    name = (label or meta["label"] or f"楼 {building_key}")[:60]
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM indoor_scenes WHERE COALESCE(world_id,'')=? AND COALESCE(building_key,'')=? "
            "AND COALESCE(building_label,'')=?",
            (world_id or "", building_key, label)).fetchone()
        if row:
            sid = row["id"]
            conn.execute("UPDATE indoor_scenes SET lat=?, lon=?, anchor_name=? WHERE id=?",
                         (lat, lon, (anchor or {}).get("name"), sid))
            conn.commit()
        else:
            sid = conn.execute(
                "INSERT INTO indoor_scenes(name, seed, width_m, depth_m, floors, plan_digest, plan_json, "
                "lat, lon, world_id, building_key, building_label, building_kind, source, anchor_name) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, plan["seed"], plan["width_m"], plan["depth_m"], plan["floors"],
                 plan["plan_digest"], json.dumps(plan, ensure_ascii=False),
                 lat, lon, world_id, building_key, label, kind, "world",
                 (anchor or {}).get("name"))).lastrowid
            conn.commit()
    out = _scene_out(_load(sid))
    out["geo"] = geo_info
    out["hint"] = meta["hint"]
    out["offset"] = None if x_m is None else {"x_m": round(x_m, 2), "z_m": round(z_m, 2)}
    return out


@router.get("/scenes")
def list_scenes(limit: int = 20):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, seed, width_m, depth_m, floors, plan_digest, created_at, "
            "lat, lon, world_id, building_key, building_label, building_kind, source, anchor_name "
            "FROM indoor_scenes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    for r in rows:
        if r.get("lat") is not None:
            r["geo_text"] = geo.fmt_geo(r["lat"], r["lon"])
    return {"scenes": rows}


@router.get("/scenes/{sid}")
def get_scene(sid: int):
    return _scene_out(_load(sid))


@router.get("/nearest")
def nearest(lat: float, lon: float, limit: int = 5):
    """中观 → 宏观反查：给一个经纬，返回最近的几栋楼（带距离/方位）。"""
    if abs(lat) > 89.9 or abs(lon) > 180:
        raise HTTPException(400, "bad_latlon")
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, lat, lon, world_id, building_key, building_label, building_kind "
            "FROM indoor_scenes WHERE lat IS NOT NULL AND lon IS NOT NULL").fetchall()]
    out = []
    per_lat = 2 * math.pi * geo.EARTH_RADIUS_KM * 1000.0 / 360.0
    per_lon = per_lat * math.cos(math.radians(lat))
    for r in rows:
        dx = (r["lon"] - lon) * per_lon
        dz = (r["lat"] - lat) * per_lat
        r["dist_m"] = round((dx * dx + dz * dz) ** 0.5, 1)
        out.append(r)
    out.sort(key=lambda r: r["dist_m"])
    return {"lat": lat, "lon": lon, "scenes": out[:max(1, min(20, limit))]}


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
