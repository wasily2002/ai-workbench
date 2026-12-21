"""进楼（宏观 → 中观）的共用实现（R42）。

HTTP（`indoor_api.from_world`）和 AI 副驾（`bldg.enter` 技能）都要做同一件事：
「给定世界 + 楼标识 + 米制偏移，得到这栋楼的室内场景（带经纬）」。
放在这里而不是各写一遍，是为了避免两条路 SQL 写差一个字段、经纬差一点——
那种 bug 在 UI 上只表现为「进楼后位置不对」，很难查。
"""

from __future__ import annotations

import json

from app import geo, indoor
from app.db import get_conn


class BldgError(Exception):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


def world_anchor(world_id: str | None) -> dict | None:
    if not world_id:
        return geo.world_anchor(None)
    with get_conn() as conn:
        row = conn.execute("SELECT manifest_json FROM worlds WHERE world_id=?",
                           (world_id,)).fetchone()
    if not row:
        # 未登记的世界（只同步了 id）：按地球量级兜底，否则进楼拿不到经纬
        return geo.world_anchor(None)
    try:
        manifest = json.loads(row["manifest_json"] or "{}")
    except (ValueError, TypeError):
        manifest = {}
    return geo.world_anchor(manifest)


def enter(world_id: str | None, building_key: str, label: str = "", kind: str = "tower",
          x_m: float | None = None, z_m: float | None = None,
          width_m: float | None = None, depth_m: float | None = None,
          floors: int | None = None) -> dict:
    """返回 {id, name, plan, anchor, geo, building, hint, offset}。同 (世界, 楼) 复用同一场景。"""
    building_key = str(building_key or "b0").strip()[:80] or "b0"
    label = str(label or "").strip()[:60]
    kind = str(kind or "tower").strip()
    if world_id is not None:
        world_id = str(world_id).strip()[:80]

    if x_m is not None:
        try:
            x_m = float(x_m)
        except (TypeError, ValueError):
            raise BldgError("bad_offset", "x_m 不是数字")
    if z_m is not None:
        try:
            z_m = float(z_m)
        except (TypeError, ValueError):
            raise BldgError("bad_offset", "z_m 不是数字")

    anchor = world_anchor(world_id)
    lat = lon = None
    geo_info = None
    if anchor and x_m is not None and z_m is not None:
        p = geo.offset_to_geo(anchor["lat"], anchor["lon"], x_m, z_m, anchor.get("radius_km"))
        lat, lon = p["lat"], p["lon"]
        off = geo.geo_to_offset(anchor["lat"], anchor["lon"], lat, lon, anchor.get("radius_km"))
        geo_info = {**off, "text": geo.fmt_geo(lat, lon),
                    "bearing_text": geo.fmt_bearing(off["bearing_deg"]),
                    "anchor_name": anchor.get("name"),
                    "anchor_lat": anchor["lat"], "anchor_lon": anchor["lon"]}

    plan, meta = indoor.plan_for_building(world_id or "local", building_key, label, kind,
                                          width_m, depth_m, floors)
    name = (label or meta["label"] or f"楼 {building_key}")[:60]
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, plan_json, width_m, depth_m, floors FROM indoor_scenes WHERE COALESCE(world_id,'')=? "
            "AND COALESCE(building_key,'')=? AND COALESCE(building_label,'')=?",
            (world_id or "", building_key, label)).fetchone()
        if row:
            sid = row["id"]
            try:
                old_plan = json.loads(row["plan_json"] or "{}")
            except (ValueError, TypeError):
                old_plan = {}
            if old_plan.get("entry"):
                # 老楼已经补齐过：一律沿用库里那份，别拿默认 footprint 覆盖人家盖好的楼
                plan = old_plan
                meta = {"hint": meta["hint"], "label": label or old_plan.get("name") or name}
            else:
                # R41 建的楼没有入口/电梯厅：按**这栋楼自己的**seed/尺寸/层数重建（户型不变）
                plan = indoor.build_plan(float(row["width_m"] or 24), float(row["depth_m"] or 18),
                                        int(row["floors"] or 4),
                                        seed=old_plan.get("seed") or indoor.seed_for(building_key))
            conn.execute(
                "UPDATE indoor_scenes SET lat=?, lon=?, anchor_name=?, plan_json=?, plan_digest=?, "
                "floors=? WHERE id=?",
                (lat, lon, (anchor or {}).get("name"),
                 json.dumps(plan, ensure_ascii=False), plan["plan_digest"], plan["floors"], sid))
            conn.commit()
            name = (label or meta.get("label") or name)[:60]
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

    anchor_block = None
    if lat is not None:
        anchor_block = {"lat": lat, "lon": lon, "text": geo.fmt_geo(lat, lon),
                        "anchor_name": (anchor or {}).get("name"), "world_id": world_id}
    return {"id": sid, "name": name, "plan": plan,
            "anchor": anchor_block,
            "building": {"key": building_key, "label": label, "kind": kind, "source": "world"},
            "hint": meta["hint"], "geo": geo_info,
            "offset": None if x_m is None else {"x_m": round(x_m, 2), "z_m": round(z_m, 2)}}


def indoor_link(world_id: str | None, building_key: str, label: str = "", kind: str = "tower",
                x_m: float | None = None, z_m: float | None = None) -> str:
    """拍一条能直接打开这栋楼的室内页链接（副驾卡片里给人点）。"""
    from urllib.parse import quote
    parts = [f"world={quote(str(world_id or ''))}", f"bid={quote(str(building_key))}"]
    if label:
        parts.append(f"label={quote(label)}")
    if kind:
        parts.append(f"kind={quote(kind)}")
    if x_m is not None:
        parts.append(f"x={x_m}")
    if z_m is not None:
        parts.append(f"z={z_m}")
    return "/hud/indoor.html?" + "&".join(parts)
