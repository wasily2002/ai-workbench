"""米制确定性物理内核（R65）。

为什么要有它
------------
工作台要做"真实世界在虚拟世界的仿真"，缺的第一块不是渲染，是**物理**：
车身怎么会翻、雨会不会把无人机压低、火星上跳多高、黑洞旁边时间/加速度是什么量级。
没有这一层，"尺寸按真实世界"只是一句装饰。

设计约束（按可商用的标准，不是演示）
------------------------------------
1. **单位只用 SI**：位置/尺寸/速度 米与米每秒，质量千克，时间秒。禁止像素、禁止"格子"。
2. **确定性**：同一初始态 + 同一 tick 数 → 同一 `state_hash`。不引入随机数，
   浮点一律 float64，哈希前按 1e-6 取整。别人可以在另一台机器上复算并对比 hash。
3. **求解顺序固定**：重力 → 空气阻力（含风）→ 积分 → 地面/刚体碰撞 → 摩擦收敛。
   顺序固定是确定性的一半，另一半是"不许用字典顺序不稳定的遍历"——这里全用 list。
4. **行星是参数，不是分支**：地球/月球/火星/巨行星/黑洞都在 `PLANETS` 里给 g、大气密度、
   声速、辐照度；黑洞额外给 `extreme=True`，因为它的 g 已无工程意义，只作尺度演示。

诚实边界：这是**刚体 + AABB + 单点接触**的内核，不是刚体动力学求解器。
没有软体、没有关节约束、没有流体；别拿它算精密装配，它负责"翻不翻、落不落、飘不飘"。
"""

from __future__ import annotations

import hashlib
import json
import math

# ---------------- 行星 ----------------

PLANETS: dict[str, dict] = {
    # 地表风：给的是"常态风"（不是静风）。地球 4 m/s 级阵风是机场常态，
    # 火星 10 m/s 级是尘暴季常态，巨行星取上层云带量级；月球/黑洞没有大气，恒为 0。
    "earth": {
        "label": "地球", "g": 9.80665, "air_density": 1.225, "radius_km": 6371.0,
        "sun_wm2": 1361.0, "default_wind": [3.4, 0.0, 2.6], "extreme": False,
    },
    "moon": {
        "label": "月球", "g": 1.62, "air_density": 0.0, "radius_km": 1737.4,
        "sun_wm2": 1361.0, "default_wind": [0.0, 0.0, 0.0], "extreme": False,
    },
    "mars": {
        "label": "火星", "g": 3.721, "air_density": 0.020, "radius_km": 3389.5,
        "sun_wm2": 586.0, "default_wind": [9.0, 0.0, 6.0], "extreme": False,
    },
    "giant": {
        "label": "巨行星", "g": 24.79, "air_density": 0.16, "radius_km": 69911.0,
        "sun_wm2": 50.0, "default_wind": [6.0, 0.0, 4.0], "extreme": False,
    },
    "blackhole": {
        # 真黑洞的 g 没有工程意义（潮汐力才是主角）；这里给 1e8 只是让"掉下去"可见，
        # 并明确标 extreme，避免有人拿它当"地球放大版"用。
        "label": "黑洞（尺度演示）", "g": 1.0e8, "air_density": 0.0, "radius_km": 1.0,
        "sun_wm2": 0.0, "default_wind": [0.0, 0.0, 0.0], "extreme": True,
    },
}

# 空气阻力：这里给的是 **Cd·A（平方米）**，不是"系数"。
# 加速度 = 0.5·ρ·(Cd·A)/m·|v_rel|·v_rel —— 所以人取 0.6 m²（1.0 Cd × 0.6 m² 迎风面积），
# 车取 2.2 m²（0.3 × 7.3），这样人在 10 m/s 风里约 0.5 m/s²、自由落体终端速度约 43 m/s，
# 和常识对得上。R65 初版把这里当成了无量纲系数，风推不动人，是被测试抓出来的。
DRAG_K = {"person": 0.60, "vehicle": 2.20, "bot": 0.30, "plant": 0.80,
          "animal": 0.40, "object": 0.50}

GRAVITY_MIN = 0.05       # 低于这个的 g 视为数据错误
GRAVITY_MAX = 1.0e9      # 高于这个只允许 extreme 行星


def planet(name: str) -> dict:
    p = PLANETS.get((name or "earth").lower())
    if not p:
        raise ValueError(f"unknown_planet:{name}")
    return {"name": (name or "earth").lower(), **p}


def env_for(planet_name: str, weather: dict | None = None) -> dict:
    """把行星参数与天气合成为这一帧的环境量。缺省即行星默认值。"""
    p = planet(planet_name)
    w = weather or {}
    g = float(w.get("g", p["g"]))
    if not (GRAVITY_MIN <= g <= GRAVITY_MAX):
        raise ValueError("gravity_out_of_range")
    if g > 100.0 and not p["extreme"]:
        raise ValueError("gravity_unrealistic_for_planet")
    wind = w.get("wind") or p["default_wind"]
    if not (isinstance(wind, (list, tuple)) and len(wind) == 3):
        raise ValueError("wind_must_be_xyz")
    rain = float(w.get("rain_mm_h", 0.0))
    if rain < 0:
        raise ValueError("rain_negative")
    sun = float(w.get("sun_wm2", p["sun_wm2"]))
    return {
        "planet": p["name"], "label": p["label"],
        "g": g, "air_density": float(w.get("air_density", p["air_density"])),
        "wind_ms": [float(x) for x in wind],
        "rain_mm_h": rain,
        "sun_wm2": max(0.0, sun),
        "extreme": bool(p["extreme"]),
        # 雨对阻力的贡献：按 mm/h 折算成等效空气密度增量（1 mm/h ≈ 0.0012 kg/m³，经验值）
        "drag_density": float(w.get("air_density", p["air_density"])) + rain * 0.0012,
    }


# ---------------- 刚体 ----------------

def make_body(b: dict, index: int = 0) -> dict:
    """校验并规范化一个刚体。缺字段用保守默认值，越界的直接拒绝。"""
    size = b.get("size") or [1.0, 1.0, 1.0]
    if not (isinstance(size, (list, tuple)) and len(size) == 3):
        raise ValueError("size_must_be_xyz_meters")
    if any(float(s) <= 0 for s in size):
        raise ValueError("size_must_be_positive")
    pos = b.get("pos") or [0.0, 0.5, 0.0]
    vel = b.get("vel") or [0.0, 0.0, 0.0]
    for v in (pos, vel):
        if not (isinstance(v, (list, tuple)) and len(v) == 3):
            raise ValueError("pos_and_vel_must_be_xyz")
    mass = float(b.get("mass", 1.0))
    if mass <= 0:
        raise ValueError("mass_must_be_positive")
    kind = str(b.get("kind") or "object")
    return {
        "id": str(b.get("id") or f"b{index + 1}"),
        "kind": kind,
        "pos": [float(x) for x in pos],
        "vel": [float(x) for x in vel],
        "size": [float(s) for s in size],
        "mass": mass,
        "static": bool(b.get("static", False)),
        "restitution": float(b.get("restitution", 0.2)),
        "friction": float(b.get("friction", 0.6)),
        "drag_k": float(b.get("drag_k", DRAG_K.get(kind, 0.004))),
    }


def _aabb(b: dict) -> tuple[float, float, float, float, float, float]:
    hx, hy, hz = b["size"][0] / 2, b["size"][1] / 2, b["size"][2] / 2
    x, y, z = b["pos"]
    return x - hx, y - hy, z - hz, x + hx, y + hy, z + hz


def _overlap(a: dict, b: dict) -> tuple[float, float, float]:
    ax0, ay0, az0, ax1, ay1, az1 = _aabb(a)
    bx0, by0, bz0, bx1, by1, bz1 = _aabb(b)
    return (min(ax1, bx1) - max(ax0, bx0),
            min(ay1, by1) - max(ay0, by0),
            min(az1, bz1) - max(az0, bz0))


def step(bodies: list[dict], env: dict, dt: float = 1 / 60) -> list[dict]:
    """推进一帧。返回新的 body 列表（不原地改入参，方便比对与重放）。"""
    if dt <= 0 or dt > 1.0:
        raise ValueError("dt_out_of_range")
    g = env["g"]
    rho = max(0.0, env["drag_density"])
    wind = env["wind_ms"]
    out = json.loads(json.dumps(bodies))          # 深拷贝，杜绝调用方状态泄漏

    # 1) 重力 + 2) 空气阻力（相对风） + 3) 半隐式欧拉积分
    for b in out:
        if b["static"]:
            continue
        vx, vy, vz = b["vel"]
        vy -= g * dt
        if rho > 0:
            k = 0.5 * rho * b["drag_k"] / b["mass"]
            rvx, rvy, rvz = vx - wind[0], vy - wind[1], vz - wind[2]
            sp = math.sqrt(rvx * rvx + rvy * rvy + rvz * rvz)
            ax, ay, az = -k * sp * rvx, -k * sp * rvy, -k * sp * rvz
            vx += ax * dt
            vy += ay * dt
            vz += az * dt
        b["vel"] = [vx, vy, vz]
        b["pos"] = [b["pos"][0] + vx * dt, b["pos"][1] + vy * dt, b["pos"][2] + vz * dt]

    # 4) 地面（y=0 平面）：单点接触，按恢复系数反弹、按摩擦削减水平速度
    for b in out:
        if b["static"]:
            continue
        bottom = b["pos"][1] - b["size"][1] / 2
        if bottom < 0.0:
            b["pos"][1] -= bottom
            if b["vel"][1] < 0:
                b["vel"][1] = -b["vel"][1] * b["restitution"]
                if abs(b["vel"][1]) < 0.05:      # 弹不动就贴地，避免无限微抖
                    b["vel"][1] = 0.0
            f = max(0.0, 1.0 - b["friction"] * dt * 10.0)
            b["vel"][0] *= f
            b["vel"][2] *= f

    # 5) 刚体两两分离（只做最小轴推出，不做旋转，够"不穿模"）
    for i in range(len(out)):
        ai = out[i]
        if ai["static"]:
            continue
        for j in range(len(out)):
            if i == j:
                continue
            bj = out[j]
            ox, oy, oz = _overlap(ai, bj)
            if ox <= 0 or oy <= 0 or oz <= 0:
                continue
            # 沿最小穿透轴推出；两方都动则各让一半
            axis, depth = min(((0, ox), (1, oy), (2, oz)), key=lambda t: t[1])
            sign = 1.0 if ai["pos"][axis] >= bj["pos"][axis] else -1.0
            move = depth * (1.0 if bj["static"] else 0.5)
            ai["pos"][axis] += sign * move
            if not bj["static"]:
                bj["pos"][axis] -= sign * move
            if ai["vel"][axis] * sign < 0:
                ai["vel"][axis] = 0.0
    return out


def state_hash(bodies: list[dict]) -> str:
    """确定性指纹：位置/速度按 1e-6 取整后序列化再 sha256。

    取整是因为 float64 的最后几位在不同 CPU/并行度下可能不同，
    而我们要的是"同一初始态同一结果"这个可对外承诺的性质，不是比特级一致。
    """
    canon = []
    for b in sorted(bodies, key=lambda x: x["id"]):
        canon.append([b["id"],
                      *[round(v, 6) for v in b["pos"]],
                      *[round(v, 6) for v in b["vel"]]])
    return hashlib.sha256(json.dumps(canon, separators=(",", ":")).encode()).hexdigest()


def simulate(bodies: list[dict], env: dict, ticks: int, dt: float = 1 / 60) -> dict:
    """跑 ticks 帧，返回终态、hash 与几个能给页面看的标量。"""
    if ticks < 0 or ticks > 100000:
        raise ValueError("ticks_out_of_range")
    cur = bodies
    for _ in range(ticks):
        cur = step(cur, env, dt)
    lowest = min((b["pos"][1] - b["size"][1] / 2) for b in cur) if cur else 0.0
    fastest = max((math.sqrt(sum(v * v for v in b["vel"])) for b in cur), default=0.0)
    return {
        "bodies": cur, "ticks": ticks, "dt": dt,
        "state_hash": state_hash(cur),
        "lowest_m": round(lowest, 6),
        "fastest_ms": round(fastest, 3),
    }
