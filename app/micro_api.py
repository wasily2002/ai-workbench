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
    """body = {start:[x,y,z], goal:[x,y,z], boxes?:[[[x0,y0,z0],[x1,y1,z1]], …], save?:true}"""
    start = body.get("start") or []
    goal = body.get("goal") or []
    if len(start) != 3 or len(goal) != 3:
        raise HTTPException(400, "start_and_goal_xyz_required")
    boxes = body.get("boxes") or []
    plan = micro.plan_pick([float(v) for v in start], [float(v) for v in goal], boxes=boxes)
    plan["plan_digest"] = micro.digest_plan(plan)

    if body.get("save", True):
        with get_conn() as conn:
            tid = conn.execute(
                "INSERT INTO micro_tasks(kind, start_json, goal_json, boxes_json, ok, grasp_ok, "
                "max_err_mm, reason, plan_digest, plan_json) VALUES ('pick',?,?,?,?,?,?,?,?,?)",
                (json.dumps(start), json.dumps(goal), json.dumps(boxes), 1 if plan["ok"] else 0,
                 1 if plan.get("grasp_ok") else 0, plan.get("max_err_mm"), plan.get("reason") or "",
                 plan["plan_digest"], json.dumps(plan, ensure_ascii=False))).lastrowid
            conn.commit()
        plan["task_id"] = tid
    return plan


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
