"""室内空间（R25）：米级房间几何 + 可行走网格 + A* 导航。

为什么从"程序化平面图"开始
------------------------
三尺度里中观是「米级房间导航与场景理解」。真做一套建筑信息模型（BIM）导入不是这一轮的活，
但**导航**这件事只依赖三样东西：房间在哪、墙在哪、人能不能穿过去。这三样都能由一份确定性平面图给出，
所以先把平面图做实：

- 用 BSP 递归切分办公楼轮廓 → 房间矩形；相邻房间在切割线上开门洞（1.0 m），
  因此**整层必然连通**（BSP 是一棵树，每条边一个门）；
- 每个 0.25 m 的网格单元要么可走、要么被墙占；门洞是把墙单元从"阻挡"里挖掉；
- 楼层之间用「楼梯单元」垂直连通：每层选离楼体中心最近的房间，在其中心挖一个竖向井；
- A* 在 (楼层, i, j) 三元组上搜，允许 4 邻接与 45° 斜走（斜走不允许切墙角），竖向只在楼梯井内。

> 单位：对外一律用米（世界坐标 x / z 与地面同轴），内部网格用 0.25 m 的整数格。

可复现：同一 `seed + 尺寸 + 层数` 永远得到同一份平面图，并给出 `plan_digest`（对规范化平面图取 sha256），
这样"这栋楼"可以入库、可以被别的节点复算、可以交给副驾当技能参数。
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from heapq import heappop, heappush

CELL = 0.25                 # 网格边长（米）
DOOR_CELLS = 4              # 门洞宽 1.0 m
MIN_ROOM_M = 5.0            # 不再往下切的最小边长
MAX_BSP_DEPTH = 5
DIAG = math.sqrt(2.0)

DIRS8 = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
         (1, 1, DIAG), (1, -1, DIAG), (-1, 1, DIAG), (-1, -1, DIAG)]


# ---------------- 平面图生成 ----------------

def _bsp(rect, rng, depth=0):
    """递归切分；返回叶子矩形列表（单位：格）。"""
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    # 两个方向都还够宽才继续切，否则会切出一堆 2 m 的小隔间（没法走路）
    if depth >= MAX_BSP_DEPTH or w * CELL < 2 * MIN_ROOM_M or h * CELL < 2 * MIN_ROOM_M:
        return [rect]
    if w * CELL >= h * CELL:
        lo, hi = int(w * 0.38), int(w * 0.62)
        cut = rng.randint(max(1, lo), max(2, hi))
        a, b = (x0, y0, x0 + cut, y1), (x0 + cut, y0, x1, y1)
    else:
        lo, hi = int(h * 0.38), int(h * 0.62)
        cut = rng.randint(max(1, lo), max(2, hi))
        a, b = (x0, y0, x1, y0 + cut), (x0, y0 + cut, x1, y1)
    return _bsp(a, rng, depth + 1) + _bsp(b, rng, depth + 1)


def _perimeter(rect):
    x0, y0, x1, y1 = rect
    for x in range(x0, x1):
        yield (x, y0)
        yield (x, y1 - 1)
    for y in range(y0, y1):
        yield (x0, y)
        yield (x1 - 1, y)


def _door_cells(a, b, rng):
    """两个相邻房间的公共边，在 20%~80% 处开一个 1 m 门洞，返回要挖掉的格子。"""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    if ax1 == bx0 or ax0 == bx1:                       # 左右邻居，公共边是竖线
        cut = ax1 if ax1 == bx0 else ax0
        lo, hi = max(ay0, by0), min(ay1, by1)
        span = hi - lo
        if span <= DOOR_CELLS + 2:
            return []
        start = rng.randint(lo + 1, hi - DOOR_CELLS - 1)
        return [(cut - 1, y) for y in range(start, start + DOOR_CELLS)] + \
               [(cut, y) for y in range(start, start + DOOR_CELLS)]
    if ay1 == by0 or ay0 == by1:                       # 上下邻居
        cut = ay1 if ay1 == by0 else ay0
        lo, hi = max(ax0, bx0), min(ax1, bx1)
        span = hi - lo
        if span <= DOOR_CELLS + 2:
            return []
        start = rng.randint(lo + 1, hi - DOOR_CELLS - 1)
        return [(x, cut - 1) for x in range(start, start + DOOR_CELLS)] + \
               [(x, cut) for x in range(start, start + DOOR_CELLS)]
    return []


def _touch(a, b) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return (ax1 == bx0 or ax0 == bx1) and min(ay1, by1) > max(ay0, by0) or \
           (ay1 == by0 or ay0 == by1) and min(ax1, bx1) > max(ax0, bx0)


def _rooms_of_floor(rects, floor, cx, cy):
    """把叶子矩形包装成房间：面积、中心、朝向标签、名字。"""
    out = []
    for i, r in enumerate(rects):
        x0, y0, x1, y1 = r
        w_m, h_m = (x1 - x0) * CELL, (y1 - y0) * CELL
        center = ((x0 + x1) / 2 * CELL, (y0 + y1) / 2 * CELL)
        dx, dy = center[0] - cx, center[1] - cy
        horiz = "西" if dx < -1.5 else ("东" if dx > 1.5 else "")
        vert = "北" if dy < -1.5 else ("南" if dy > 1.5 else "")
        out.append({"idx": i, "floor": floor, "rect": [round(x0 * CELL, 2), round(y0 * CELL, 2),
                                                        round(x1 * CELL, 2), round(y1 * CELL, 2)],
                    "w": round(w_m, 2), "h": round(h_m, 2), "area": round(w_m * h_m, 1),
                    "center": [round(center[0], 2), round(center[1], 2)],
                    "bearing": (vert + horiz) or "中"})
    out.sort(key=lambda r: -r["area"])
    for k, r in enumerate(out):
        r["name"] = ("主厅" if k == 0 else f"房间{k + 1}")
        r["label"] = f"F{floor} {r['bearing']} {r['name']}"
    return out


def _entry_of(floor1: dict, nx: int, ny: int) -> dict:
    """南墙入口：在贴南墙的房间上开一个 1 m 门洞，给出「门内」与「门外」两个点。

    为什么固定南墙：三尺度里宏观楼是朝街的，进楼这件事必须有个约定俗成的门；
    随机挑一面墙会让「从星图那侧走过来」变成撞墙。
    """
    rooms = floor1["rooms"]
    south = [r for r in rooms if abs(r["rect"][3] - ny * CELL) < 1e-6]
    if not south:
        south = rooms
    # 优先把门开在「主厅」上（真实楼的大门进大堂）；主厅不在南侧才挑离中线最近的南侧房间
    lobby = [r for r in south if r["name"] == "主厅"]
    target = lobby[0] if lobby else min(south, key=lambda r: abs(r["center"][0] - nx * CELL / 2))
    cx_cell = int(round(target["center"][0] / CELL))
    cx_cell = max(1, min(nx - 2, cx_cell))
    y = ny - 1
    blocked = {(int(a), int(b)) for a, b in floor1["blocked"]}
    for x in range(cx_cell, cx_cell + 4):
        blocked.discard((x, y))
    floor1["blocked"] = sorted([list(c) for c in blocked])
    inside = {"x": round((cx_cell + 0.5) * CELL, 2), "z": round((y - 1.5) * CELL, 2)}
    outside = {"x": inside["x"], "z": round(ny * CELL + 1.5, 2)}
    return {"cell": [cx_cell, y], "x": inside["x"], "z": inside["z"], "inside": inside,
            "outside": outside, "room": target["name"], "floor": 1, "facing": "南"}


def _lift_of(floors_data: list, floors: int) -> dict | None:
    """电梯厅：沿用楼梯井的位置（同一竖向井），给它一个能被 UI 说出来的名字。"""
    st = floors_data[0].get("stairs") if floors_data else None
    if not st:
        return None
    return {"x": st["x"], "y": st["y"], "cells": st["cells"], "floors": list(range(1, floors + 1)),
            "label": "电梯厅", "room": st.get("room")}


def build_plan(width_m: float = 32.0, depth_m: float = 22.0, floors: int = 2, seed: int = 20261221) -> dict:
    """生成一份楼体平面图：房间、阻挡格、楼梯井、字母网格（给调试与测试看）。"""
    width_m = max(10.0, min(120.0, float(width_m)))
    depth_m = max(10.0, min(120.0, float(depth_m)))
    floors = max(1, min(8, int(floors)))
    nx, ny = int(round(width_m / CELL)), int(round(depth_m / CELL))
    cx, cy = width_m / 2, depth_m / 2

    floors_data = []
    rects_per_floor = []
    for f in range(1, floors + 1):
        rng = random.Random(f"{seed}:{f}")
        rects_per_floor.append(_bsp((0, 0, nx, ny), rng))

    # 楼梯井：全楼共用同一个平面位置（否则上下两层的楼梯格对不上，竖向永远连不通）
    shaft = None
    if floors > 1:
        base_rooms = _rooms_of_floor(rects_per_floor[0], 1, cx, cy)
        nearest = min(base_rooms, key=lambda r: math.hypot(r["center"][0] - cx, r["center"][1] - cy))
        sx, sy = int(nearest["center"][0] / CELL), int(nearest["center"][1] / CELL)
        shaft = {"x": sx, "y": sy, "cells": [[sx, sy], [sx + 1, sy], [sx, sy + 1], [sx + 1, sy + 1]]}

    for f in range(1, floors + 1):
        rng = random.Random(f"{seed}:{f}:doors")
        rects = rects_per_floor[f - 1]
        rooms = _rooms_of_floor(rects, f, cx, cy)
        blocked = set()
        for r in rects:
            blocked.update(_perimeter(r))
        doors = []
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                if _touch(rects[i], rects[j]):
                    cells = _door_cells(rects[i], rects[j], rng)
                    if cells:
                        doors.append({"a": i, "b": j, "cells": [list(c) for c in cells]})
                        for c in cells:
                            blocked.discard(c)
        stairs = dict(shaft) if shaft else None
        if stairs:
            for c in stairs["cells"]:
                blocked.discard(tuple(c))
            stairs["room"] = rooms[0]["idx"]
        floors_data.append({"floor": f, "rooms": rooms, "doors": doors, "stairs": stairs,
                            "blocked": sorted([list(c) for c in blocked])})

    entry = _entry_of(floors_data[0], nx, ny)
    lift = _lift_of(floors_data, floors)
    plan = {"width_m": width_m, "depth_m": depth_m, "floors": floors, "seed": seed,
            "cell_m": CELL, "grid": [nx, ny], "floors_data": floors_data,
            "entry": entry, "lift": lift}
    plan["plan_digest"] = digest(plan)
    return plan


# 宏观楼种 → 中观楼体规模（R41）：星图里那栋楼是什么，进楼后的平面就该多大
KIND_FOOTPRINT = {
    "core": {"width_m": 48.0, "depth_m": 32.0, "floors": 3, "hint": "图书馆核心：三层通高中庭"},
    "tower": {"width_m": 24.0, "depth_m": 18.0, "floors": 4, "hint": "图书馆塔：窄面宽、多层书库"},
    "datacenter": {"width_m": 60.0, "depth_m": 40.0, "floors": 3, "hint": "数据中心：大平层机柜区"},
    "gallery": {"width_m": 40.0, "depth_m": 28.0, "floors": 2, "hint": "展馆：两层通高展厅"},
}


def seed_for(key: str) -> int:
    """同一个 (世界, 楼) 永远得到同一个 seed —— 楼是钉在坐标上的，不能每次刷新都换内部结构。"""
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 1_000_000_007


def plan_for_building(world_id: str, building_key: str, label: str = "", kind: str = "tower",
                      width_m: float | None = None, depth_m: float | None = None,
                      floors: int | None = None) -> tuple[dict, dict]:
    """按宏观楼的标识生成/复用一份平面：返回 (plan, meta)。"""
    fp = KIND_FOOTPRINT.get(kind) or KIND_FOOTPRINT["tower"]
    w = float(width_m or fp["width_m"])
    d = float(depth_m or fp["depth_m"])
    fl = int(floors or fp["floors"])
    seed = seed_for(f"{world_id}|{building_key}|{label}")
    plan = build_plan(width_m=w, depth_m=d, floors=fl, seed=seed)
    meta = {"world_id": world_id, "building_key": building_key, "label": label or building_key,
            "kind": kind, "seed": seed, "hint": fp["hint"]}
    return plan, meta


def digest(plan: dict) -> str:
    """对平面图取摘要：同一 seed/尺寸/层数必须得到同一摘要（可用于节点复算与缓存键）。"""
    core = {k: plan[k] for k in ("width_m", "depth_m", "floors", "seed", "cell_m", "grid",
                                 "floors_data", "entry", "lift") if k in plan}
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------- 索引与查询 ----------------

class Grid:
    """一份平面图的行走索引（按需构建，避免每次寻路都解析 JSON）。"""

    def __init__(self, plan: dict):
        self.plan = plan
        self.nx, self.ny = plan["grid"]
        self.blocked = {}
        self.stairs = {}
        for fd in plan["floors_data"]:
            f = fd["floor"]
            self.blocked[f] = {(int(x), int(y)) for x, y in fd["blocked"]}
            st = fd.get("stairs")
            self.stairs[f] = {(int(c[0]), int(c[1])) for c in st["cells"]} if st else set()

    def walkable(self, f: int, x: int, y: int) -> bool:
        if f not in self.blocked:
            return False
        if not (0 <= x < self.nx and 0 <= y < self.ny):
            return False
        return (x, y) not in self.blocked[f]

    def cell_of(self, x_m: float, z_m: float) -> tuple[int, int]:
        return int(x_m / CELL), int(z_m / CELL)

    def to_m(self, cell) -> tuple[float, float]:
        return round((cell[0] + 0.5) * CELL, 2), round((cell[1] + 0.5) * CELL, 2)

    def room_at(self, f: int, x_m: float, z_m: float) -> dict | None:
        for room in self.plan["floors_data"][f - 1]["rooms"]:
            x0, y0, x1, y1 = room["rect"]
            if x0 <= x_m <= x1 and y0 <= z_m <= y1:
                return room
        return None

    def nearest_free(self, f: int, cell) -> tuple[int, int]:
        """把一个落在墙上/界外的点吸附到最近的可走格（螺旋搜索，最多 12 格 = 3 m）。"""
        x, y = cell
        if self.walkable(f, x, y):
            return x, y
        for r in range(1, 13):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    if self.walkable(f, x + dx, y + dy):
                        return x + dx, y + dy
        return x, y


def astar(grid: Grid, start: tuple[int, int, int], goal: tuple[int, int, int]):
    """在 (floor, i, j) 上搜路。返回格子路径（含起终点）或 None。"""
    sf, sx, sy = start
    gf, gx, gy = goal
    sx, sy = grid.nearest_free(sf, (sx, sy))
    gx, gy = grid.nearest_free(gf, (gx, gy))
    if not grid.walkable(sf, sx, sy) or not grid.walkable(gf, gx, gy):
        return None
    openq = [(0.0, (sf, sx, sy))]
    came: dict = {}
    cost = {(sf, sx, sy): 0.0}
    seen = set()
    while openq:
        _, cur = heappop(openq)
        if cur in seen:
            continue
        seen.add(cur)
        if cur == (gf, gx, gy):
            path = [cur]
            while cur in came:
                cur = came[cur]
                path.append(cur)
            return path[::-1]
        f, i, j = cur
        for dx, dy, w in DIRS8:
            ni, nj = i + dx, j + dy
            if not grid.walkable(f, ni, nj):
                continue
            if dx and dy and not (grid.walkable(f, i + dx, j) and grid.walkable(f, i, j + dy)):
                continue                      # 不许切墙角
            nxt = (f, ni, nj)
            nc = cost[cur] + w
            if nc < cost.get(nxt, 1e18):
                cost[nxt] = nc
                came[nxt] = cur
                h_cost = math.hypot(ni - gx, nj - gy) + abs(f - gf) * 6.0
                heappush(openq, (nc + h_cost, nxt))
        for df in (-1, 1):
            nf = f + df
            if nf not in grid.stairs:
                continue
            # 竖向只在楼梯井里，且两层都要是可走格
            if (i, j) in grid.stairs.get(f, set()) and (i, j) in grid.stairs.get(nf, set()) \
                    and grid.walkable(nf, i, j):
                nxt = (nf, i, j)
                nc = cost[cur] + 8.0          # 一层楼梯按 2 m 等效代价（一步一格）
                if nc < cost.get(nxt, 1e18):
                    cost[nxt] = nc
                    came[nxt] = cur
                    heappush(openq, (nc + math.hypot(i - gx, j - gy), nxt))
    return None


def _line_clear(grid: Grid, a, b) -> bool:
    """两点间（同一层）直线是否全程可走：按 0.8 格采样，够用且比逐格 Bresenham 简单。"""
    fa, ax, ay = a
    fb, bx, by = b
    if fa != fb:
        return False
    dist = math.hypot(bx - ax, by - ay)
    steps = max(1, int(dist / 0.8))
    for k in range(steps + 1):
        t = k / steps
        x = round(ax + (bx - ax) * t)
        y = round(ay + (by - ay) * t)
        if not grid.walkable(fa, x, y):
            return False
    return True


def simplify(grid: Grid, path: list) -> list:
    """拉直路径：能一条直线走到就跳过中间点（保留换层点，换层必须显式）。"""
    if len(path) <= 2:
        return list(path)
    out = [path[0]]
    i = 0
    while i < len(path) - 1:
        j = len(path) - 1
        while j > i + 1:
            if path[j][0] == path[i][0] and _line_clear(grid, path[i], path[j]):
                break
            j -= 1
        out.append(path[j])
        i = j
    return out


def route(plan: dict, start_m: dict, goal_m: dict) -> dict:
    """对外路由：start/goal = {x, z, floor?}，start 也可传 {"entry": true} = 从南门进来。"""
    grid = Grid(plan)
    if start_m.get("entry"):
        e = plan.get("entry") or {}
        start_m = {"x": e.get("x", plan["width_m"] / 2), "z": e.get("z", plan["depth_m"] - 0.5),
                   "floor": e.get("floor", 1)}
    sf = int(start_m.get("floor") or 1)
    gf = int(goal_m.get("floor") or 1)
    s_cell = (*grid.cell_of(float(start_m["x"]), float(start_m["z"])),)
    g_cell = (*grid.cell_of(float(goal_m["x"]), float(goal_m["z"])),)
    path = astar(grid, (sf, s_cell[0], s_cell[1]), (gf, g_cell[0], g_cell[1]))
    if not path:
        return {"ok": False, "length_m": None, "waypoints": [], "floors": [], "message": "两点之间没有通路"}
    path = simplify(grid, path)
    pts = []
    length = 0.0
    prev = None
    for (f, i, j) in path:
        x, z = grid.to_m((i, j))
        if prev is not None and prev[2] == f:
            length += math.hypot(x - prev[0], z - prev[1])
        elif prev is not None:
            length += 2.0                     # 换层按 2 m 计
        pts.append({"x": x, "z": z, "floor": f})
        prev = (x, z, f)
    return {"ok": True, "length_m": round(length, 1), "waypoints": pts,
            "floors": sorted({p["floor"] for p in pts}),
            "message": f"{len(pts)} 个转折点，直线距离 {round(length, 1)} m"}


def ascii_map(plan: dict, floor: int = 1, max_w: int = 64) -> str:
    """把一层画成字符画：`#` 墙、`.` 可走、`S` 楼梯、房间首字母作标记。不追求好看，追求能断言。"""
    grid = Grid(plan)
    nx, ny = grid.nx, grid.ny
    step = 1
    rows = []
    marks = {}
    for room in plan["floors_data"][floor - 1]["rooms"]:
        x0, y0, x1, y1 = room["rect"]
        cx, cz = grid.cell_of((x0 + x1) / 2, (y0 + y1) / 2)
        marks[(cx, cz)] = "M" if room["name"] == "主厅" else room["name"][-1]
    st = grid.stairs.get(floor) or set()
    for y in range(0, ny, step):
        line = []
        for x in range(0, nx, step):
            if (x, y) in marks:
                line.append(marks[(x, y)])
            elif (x, y) in st:
                line.append("S")
            else:
                line.append("." if grid.walkable(floor, x, y) else "#")
        rows.append("".join(line))
    return "\n".join(rows)


def summarize(plan: dict) -> dict:
    rooms = sum(len(f["rooms"]) for f in plan["floors_data"])
    area = sum(r["area"] for f in plan["floors_data"] for r in f["rooms"])
    return {"width_m": plan["width_m"], "depth_m": plan["depth_m"], "floors": plan["floors"],
            "rooms": rooms, "area_m2": round(area, 1), "plan_digest": plan["plan_digest"]}
