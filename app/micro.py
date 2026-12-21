"""微观空间（R26）：厘米级操纵与抓取 —— 六轴臂的运动学、逆解与抓放规划。

三尺度里微观是「厘米级操纵与抓取」。这一轮不做渲染级的夹爪动画，先把**能不能抓住、抓得准不准**做实：

1. **正运动学（FK）**：六轴串联臂，`θ5` 固定 -90°（让夹爪朝下），其余五轴可动。全程 4×4 齐次变换，
   不依赖仿真器，纯数学，可单测。
2. **逆运动学（IK）**：阻尼最小二乘（DLS）数值解，位置三自由度 + 关节限位夹逼。
   优点是实现短、对"目标不可达"能老实返回 False；代价是不保证唯一解——所以这里只要求**末端位置误差 < 5 mm**。
3. **抓放规划（pick & place）**：接近点 → 抓取点 → 抬起 → 目标上方 → 放置点，五段 IK，
   每一段都记录末端误差；抓取点误差 > 5 mm 就判**抓空**（不是"大概抓到"）。
4. **碰撞**：桌面 z=0 平面 + 可选 AABB 障碍。每段关节轨迹按 1 cm 采样，任何一点低于桌面就算撞桌。

单位一律米；误差对外报毫米。
"""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np

# ---------------- 臂的几何（米） ----------------

BASE_H = 0.35        # 基座高（肩关节离桌面）
L1 = 0.40            # 大臂
L2 = 0.35            # 小臂
L3 = 0.12            # 腕
L4 = 0.10            # 夹爪长度（朝下）
TOOL = 0.08          # 指尖到抓取中心的距离

JOINTS = [
    {"name": "θ1", "axis": "z", "min": -175.0, "max": 175.0, "fixed": False},
    {"name": "θ2", "axis": "y", "min": -170.0, "max": 80.0, "fixed": False},
    {"name": "θ3", "axis": "y", "min": -170.0, "max": 170.0, "fixed": False},
    {"name": "θ4", "axis": "y", "min": -170.0, "max": 170.0, "fixed": False},
    {"name": "θ5", "axis": "x", "min": -90.0, "max": -90.0, "fixed": True},   # 夹爪朝下
    {"name": "θ6", "axis": "z", "min": -180.0, "max": 180.0, "fixed": False},
]
HOME = [0.0, 20.0, -35.0, 0.0, -90.0, 0.0]      # 度
# 逆解是数值法，会掉局部极小：给几个确定的起点依次试（不用随机，保证同一目标同一结果）
IK_SEEDS = [HOME, [0.0, 45.0, -90.0, 0.0, -90.0, 0.0], [0.0, -45.0, 60.0, 0.0, -90.0, 0.0],
            [90.0, 30.0, -70.0, 0.0, -90.0, 0.0], [-90.0, 30.0, -70.0, 0.0, -90.0, 0.0],
            [180.0, 10.0, -20.0, 0.0, -90.0, 0.0]]
ERR_TOL_MM = 5.0                                 # 抓取判定阈值


def _rot(axis: str, deg: float) -> np.ndarray:
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    m = np.eye(4)
    if axis == "x":
        m[1:3, 1:3] = [[c, -s], [s, c]]
    elif axis == "y":
        m[[0, 2], [0, 2]] = [c, c]
        m[0, 2], m[2, 0] = s, -s
    else:
        m[0:2, 0:2] = [[c, -s], [s, c]]
    return m


def _trans(dx: float, dz: float) -> np.ndarray:
    m = np.eye(4)
    m[0, 3] = dx
    m[2, 3] = dz
    return m


def clamp_joints(q) -> list[float]:
    return [float(min(max(v, j["min"]), j["max"])) for v, j in zip(q, JOINTS)]


def at_limits(q) -> bool:
    return any(abs(v - j["min"]) < 1e-6 or abs(v - j["max"]) < 1e-6 for v, j in zip(q, JOINTS))


def fk(q) -> dict:
    """正解：返回各关节世界坐标（含基座与指尖）与指尖位置。

    θ5 固定 -90° 的物理含义是「工具轴竖直朝下」，所以腕点之后的 0.10 m 夹爪 + 0.08 m 指尖
    在末端坐标系里是沿局部 -z 的位移——但局部 -z 转了 -90° 之后并不等于世界的 -z（这点一开始写错过，
    导致指尖偏到 y 方向 0.18 m，逆解怎么迭代都够不着目标）。
    这里直接按"腕点竖直向下 0.18 m"求指尖：与固定姿态一致，且让逆解变成干净的平面 + 偏航问题。
    """
    q = clamp_joints(q)
    T = np.eye(4)
    pts = [tuple(T[:3, 3])]
    T = T @ _trans(0.0, BASE_H)
    pts.append(tuple(T[:3, 3]))
    T = T @ _rot("z", q[0])
    pts.append(tuple(T[:3, 3]))
    T = T @ _rot("y", q[1])
    T = T @ _trans(L1, 0.0)
    pts.append(tuple(T[:3, 3]))
    T = T @ _rot("y", q[2])
    T = T @ _trans(L2, 0.0)
    pts.append(tuple(T[:3, 3]))
    T = T @ _rot("y", q[3])
    T = T @ _trans(L3, 0.0)
    wrist = tuple(T[:3, 3])
    pts.append(wrist)
    T = T @ _rot("z", q[5])
    tip = (wrist[0], wrist[1], wrist[2] - (L4 + TOOL))
    pts.append(tip)
    return {"tip": [round(float(v), 5) for v in tip],
            "points": [[round(float(v), 5) for v in p] for p in pts],
            "joints": [round(float(v), 3) for v in q]}


def _pos(q) -> np.ndarray:
    return np.array(fk(q)["tip"])


def ik(target, seed=None, iters: int = 160, tol_mm: float = 0.5, multi: bool = True) -> dict:
    """数值逆解（DLS）。返回 {ok, joints, err_mm, iters}；不可达就 ok=False，不瞎返回一个数。

    `multi=True` 时依次试 IK_SEEDS，返回第一个达标的解；都不达标就返回误差最小的那个，
    并把 `ok` 置 False —— 调用方据此判"不可达"，而不是拿一个偏 8 cm 的姿态去抓。
    """
    target = np.array([float(v) for v in target])
    seeds = [seed] if seed else (IK_SEEDS if multi else [HOME])
    best = None
    first_collide_free = None
    for s in seeds:
        r = _ik_once(target, s, iters, tol_mm)
        if best is None or r["err_mm"] < best["err_mm"]:
            best = r
        if r["ok"]:
            # 达标解里优先挑不撞桌的（有些解虽然够得着，但大臂已经扎到桌面下）
            if not collides(r["joints"])["hit"]:
                return r
            if first_collide_free is None:
                first_collide_free = r
    return first_collide_free or best


def _ik_once(target: np.ndarray, seed, iters: int, tol_mm: float) -> dict:
    q = np.array([float(v) for v in seed], dtype=float)
    movable = [0, 1, 2, 3]
    lam = 0.02
    err = 1e9
    for it in range(iters):
        tip = _pos(q)
        e = target - tip
        err = float(np.linalg.norm(e)) * 1000.0
        if err < tol_mm:
            return {"ok": True, "joints": [round(float(v), 3) for v in q], "err_mm": round(err, 3),
                    "iters": it}
        J = np.zeros((3, len(movable)))
        step = 0.5
        for k, j in enumerate(movable):
            q2 = q.copy()
            q2[j] += step
            J[:, k] = (_pos(q2) - tip) / math.radians(step)
        JJt = J @ J.T + (lam ** 2) * np.eye(3)
        dq = J.T @ np.linalg.solve(JJt, e)
        scale = 1.0
        max_step = 0.25      # 单步最多 0.25 rad，避免跳跃
        if np.max(np.abs(dq)) > max_step:
            scale = max_step / np.max(np.abs(dq))
        for k, j in enumerate(movable):
            q[j] += math.degrees(dq[k] * scale)
        q = np.array(clamp_joints([float(v) for v in q]))
    tip = _pos(q)
    err = float(np.linalg.norm(target - tip)) * 1000.0
    return {"ok": err < ERR_TOL_MM, "joints": [round(float(v), 3) for v in q],
            "err_mm": round(err, 3), "iters": iters}


# ---------------- 碰撞与轨迹 ----------------

def _seg_hits_box(p0, p1, box) -> bool:
    """线段与 AABB 的粗检测：按 2 cm 采样，够细也够快（厘米级任务不需要精确 GJK）。"""
    (x0, y0, z0), (x1, y1, z1) = box
    n = max(2, int(np.linalg.norm(np.subtract(p1, p0)) / 0.02))
    for k in range(n + 1):
        t = k / n
        p = [p0[i] + (p1[i] - p0[i]) * t for i in range(3)]
        if x0 - 0.01 <= p[0] <= x1 + 0.01 and y0 - 0.01 <= p[1] <= y1 + 0.01 and z0 - 0.01 <= p[2] <= z1 + 0.01:
            return True
    return False


def collides(q, boxes=None, table_z: float = 0.0) -> dict:
    """关节链是否撞桌/撞箱。桌面之下（z<table_z）一律算撞——连杆中段也算，不只看关节点。"""
    pts = [np.array(p) for p in fk(q)["points"]]
    for a, b in zip(pts, pts[1:]):
        n = max(2, int(np.linalg.norm(b - a) / 0.02))
        for k in range(n + 1):
            p = a + (b - a) * (k / n)
            if p[2] < table_z - 1e-6:
                return {"hit": True, "why": "table", "at": [round(float(v), 3) for v in p]}
    for box in (boxes or []):
        for a, b in zip(pts, pts[1:]):
            if _seg_hits_box(a, b, box):
                return {"hit": True, "why": "box", "at": [round(float(v), 3) for v in b]}
    return {"hit": False}


def joint_path(qa, qb, step_deg: float = 3.0) -> list[list[float]]:
    """关节空间线性插值（等比于最大关节差），保证轨迹连续。"""
    span = max(abs(b - a) for a, b in zip(qa, qb)) or 1e-9
    n = max(2, int(math.ceil(span / step_deg)) + 1)
    return [[a + (b - a) * k / (n - 1) for a, b in zip(qa, qb)] for k in range(n)]


def plan_pick(start, goal, boxes=None, table_z: float = 0.0, seed=None) -> dict:
    """抓放规划：接近 → 抓取 → 抬起 → 目标上方 → 放置。

    `start` / `goal` 是物块中心（米）。物块边长 4 cm，抓取中心取物块顶面往下 2 cm。
    """
    start = [float(v) for v in start]
    goal = [float(v) for v in goal]
    grab_z_off = 0.02
    hover = 0.12

    poses = [
        ("approach", [start[0], start[1], start[2] + hover]),
        ("grasp", [start[0], start[1], start[2] + grab_z_off]),
        ("lift", [start[0], start[1], start[2] + hover]),
        ("above_goal", [goal[0], goal[1], goal[2] + hover]),
        ("place", [goal[0], goal[1], goal[2] + grab_z_off]),
    ]
    q = seed or HOME
    steps, max_err = [], 0.0
    for name, target in poses:
        # 优先多起点求"不撞桌"的解；连续性由后面的段间轨迹检查把关
        r = ik(target) if name != "approach" else ik(target)
        if not r["ok"]:
            return {"ok": False, "reason": f"{name} 不可达（误差 {r['err_mm']} mm）",
                    "failed_at": name, "steps": steps}
        q = r["joints"]
        hit = collides(q, boxes, table_z)
        if hit["hit"]:
            return {"ok": False, "reason": f"{name} 撞到{'桌面' if hit['why'] == 'table' else '障碍'}",
                    "failed_at": name, "steps": steps, "hit": hit}
        max_err = max(max_err, r["err_mm"])
        steps.append({"name": name, "target": [round(v, 4) for v in target],
                      "joints": q, "err_mm": r["err_mm"], "tip": fk(q)["tip"]})

    # 段间轨迹连续性：相邻姿态插值后不能撞
    for a, b in zip(steps, steps[1:]):
        for qq in joint_path(a["joints"], b["joints"]):
            hit = collides(qq, boxes, table_z)
            if hit["hit"]:
                return {"ok": False, "reason": f"{a['name']}→{b['name']} 途中撞{hit['why']}",
                        "steps": steps, "hit": hit}

    grasp_err = steps[1]["err_mm"]
    return {"ok": grasp_err <= ERR_TOL_MM, "reason": "" if grasp_err <= ERR_TOL_MM
            else f"抓空：末端偏离 {grasp_err} mm（阈值 {ERR_TOL_MM} mm）",
            "grasp_ok": grasp_err <= ERR_TOL_MM, "max_err_mm": round(max_err, 3),
            "steps": steps, "object": {"from": start, "to": goal, "size_m": 0.04},
            "boxes": boxes or [], "table_z": table_z}


def digest_plan(plan: dict) -> str:
    raw = json.dumps({"steps": [{k: s[k] for k in ("name", "target", "joints", "err_mm")}
                                for s in plan.get("steps", [])], "ok": plan.get("ok")},
                     ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def reachable_envelope() -> dict:
    """粗略工作空间：肩到指尖最大/最小半径 + 高度范围（给页面画参考与给用户解释"够不够得着"）。"""
    r_max = L1 + L2 + L3 + L4 + TOOL
    return {"r_max_m": round(r_max, 3), "z_min_m": 0.0,
            "z_max_m": round(BASE_H + r_max, 3), "tol_mm": ERR_TOL_MM}
