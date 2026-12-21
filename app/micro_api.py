"""微观空间 HTTP 面（R26）：正解、逆解、抓放规划、任务记录。"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from app import micro
from app.db import get_conn

router = APIRouter(prefix="/api/micro", tags=["micro"])


@router.get("/arm")
def arm():
    """臂的参数：关节及限位、连杆尺寸、工作空间包络、抓取阈值。"""
    return {"joints": micro.JOINTS, "home": micro.HOME,
            "links": {"base_h": micro.BASE_H, "l1": micro.L1, "l2": micro.L2,
                      "l3": micro.L3, "gripper": micro.L4, "tool": micro.TOOL},
            "envelope": micro.reachable_envelope(), "tol_mm": micro.ERR_TOL_MM}


@router.post("/fk")
def forward(body: dict):
    q = body.get("joints") or micro.HOME
    if len(q) != len(micro.JOINTS):
        raise HTTPException(400, "six_joints_required")
    return micro.fk(q)


@router.post("/ik")
def inverse(body: dict):
    t = body.get("target") or []
    if len(t) != 3:
        raise HTTPException(400, "target_xyz_required")
    return micro.ik([float(v) for v in t])


@router.post("/pick")
def pick(body: dict):
    """body = {start:[x,y,z], goal:[x,y,z], boxes?:[[[x0,y0,z0],[x1,y1,z1]], …], save?:true, bench_id?}"""
    start = body.get("start") or []
    goal = body.get("goal") or []
    if len(start) != 3 or len(goal) != 3:
        raise HTTPException(400, "start_and_goal_xyz_required")
    boxes = body.get("boxes") or []
    bench_id = body.get("bench_id")
    if bench_id is not None:
        try:
            bench_id = int(bench_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "bad_bench_id")
        with get_conn() as conn:
            if not conn.execute("SELECT 1 FROM micro_benches WHERE id=?", (bench_id,)).fetchone():
                raise HTTPException(404, "bench_not_found")
    plan = micro.plan_pick([float(v) for v in start], [float(v) for v in goal], boxes=boxes)
    plan["plan_digest"] = micro.digest_plan(plan)

    if body.get("save", True):
        with get_conn() as conn:
            tid = conn.execute(
                "INSERT INTO micro_tasks(kind, start_json, goal_json, boxes_json, ok, grasp_ok, "
                "max_err_mm, reason, plan_digest, plan_json, bench_id) VALUES ('pick',?,?,?,?,?,?,?,?,?,?)",
                (json.dumps(start), json.dumps(goal), json.dumps(boxes), 1 if plan["ok"] else 0,
                 1 if plan.get("grasp_ok") else 0, plan.get("max_err_mm"), plan.get("reason") or "",
                 plan["plan_digest"], json.dumps(plan, ensure_ascii=False), bench_id)).lastrowid
            conn.commit()
        plan["task_id"] = tid
    return plan


# ---------------- R43：工位（室内 → 微观的接缝） ----------------

def _bench_out(row: dict) -> dict:
    return {"id": row["id"], "scene_id": row["scene_id"], "room": row["room"],
            "floor": row["floor"], "label": row.get("label") or row["room"],
            "world_id": row.get("world_id"), "lat": row.get("lat"), "lon": row.get("lon"),
            "created_at": row.get("created_at")}


@router.post("/benches")
def create_bench(body: dict | None = None):
    """给室内某个房间钉一张工位：{scene_id, room, floor?, label?}。

    同一 (scene, room) 只留一张——工位是房间的属性，不是每次点都新开一张桌子。
    """
    b = body or {}
    try:
        scene_id = int(b.get("scene_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "bad_scene_id")
    room = str(b.get("room") or "").strip()
    if not room:
        raise HTTPException(400, "room_required")
    with get_conn() as conn:
        scene = conn.execute(
            "SELECT id, name, floors, plan_json, lat, lon, world_id FROM indoor_scenes WHERE id=?",
            (scene_id,)).fetchone()
        if not scene:
            raise HTTPException(404, "scene_not_found")
        floor = int(b.get("floor") or 1)
        label = str(b.get("label") or "").strip()[:40] or f"{scene['name']} · {room}"
        conn.execute(
            "INSERT INTO micro_benches(scene_id, room, floor, label, world_id, lat, lon) "
            "VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(scene_id, room) DO UPDATE SET floor=excluded.floor, label=excluded.label",
            (scene_id, room, floor, label, scene["world_id"], scene["lat"], scene["lon"]))
        conn.commit()
        row = conn.execute("SELECT * FROM micro_benches WHERE scene_id=? AND room=?",
                           (scene_id, room)).fetchone()
        out = _bench_out(dict(row))
    out["scene_name"] = scene["name"]
    out["hint"] = ("工位已钉在这间房上：微观页的抓放会带着这条链路（世界 → 楼 → 房间 → 工位）。")
    return out


@router.get("/benches")
def list_benches(scene_id: int | None = None, limit: int = 20):
    sql = "SELECT * FROM micro_benches"
    args: tuple = ()
    if scene_id is not None:
        sql += " WHERE scene_id=?"
        args = (scene_id,)
    sql += " ORDER BY id DESC LIMIT ?"
    args = args + (limit,)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    return {"benches": [_bench_out(r) for r in rows]}


@router.get("/benches/{bid}")
def get_bench(bid: int):
    """微观页深链用：一次拿到工位 + 它所在的楼/房间/经纬，画面包屑不必再请求两次。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM micro_benches WHERE id=?", (bid,)).fetchone()
        if not row:
            raise HTTPException(404, "bench_not_found")
        b = _bench_out(dict(row))
        scene = conn.execute(
            "SELECT id, name, floors, width_m, depth_m, lat, lon, world_id, building_key, "
            "building_label, building_kind, anchor_name FROM indoor_scenes WHERE id=?",
            (b["scene_id"],)).fetchone()
    if scene:
        s = dict(scene)
        b["scene"] = s
        if s.get("lat") is not None:
            from app import geo
            b["geo"] = {"text": geo.fmt_geo(s["lat"], s["lon"]),
                        "anchor_name": s.get("anchor_name")}
    return b


@router.get("/tasks")
def tasks(limit: int = 20):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, kind, start_json, goal_json, ok, grasp_ok, max_err_mm, reason, "
            "plan_digest, created_at FROM micro_tasks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    for r in rows:
        r["start"] = json.loads(r.pop("start_json"))
        r["goal"] = json.loads(r.pop("goal_json"))
        r["ok"] = bool(r["ok"])
        r["grasp_ok"] = bool(r["grasp_ok"])
    return {"tasks": rows}
