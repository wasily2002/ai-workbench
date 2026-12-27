# -*- coding: utf-8 -*-
"""加工方式 API（R175）。

GET  /api/machining/catalog             材料 / 工艺 / 谁能做谁
POST /api/machining/plan   {mat,L,W,T,prompt}   工序链 + 每步参数 + 时间
GET  /api/machining/check?mat=&proc=    这个工艺能不能做这个材料，不能就给替代
POST /api/machining/path   {mat,L,W,T,proc}     刀路点列（mm），前端照着画
"""
from __future__ import annotations

import math

from fastapi import APIRouter

from app import machining as mc

router = APIRouter(prefix="/api/machining", tags=["machining"])


@router.get("/catalog")
def catalog():
    return {"ok": True, **mc.catalog()}


@router.post("/plan")
def plan(body: dict):
    mat = (body.get("mat") or "wood_pine").strip()
    if mat not in mc.MATS:
        return {"ok": False, "error": "unknown_material", "detail": "材料不在库里：" + mat,
                "mats": sorted(mc.MATS)}
    try:
        L = float(body.get("L") or 600)
        W = float(body.get("W") or 400)
        T = float(body.get("T") or 20)
    except Exception:
        return {"ok": False, "error": "bad_size"}
    L = max(20.0, min(L, 4000))
    W = max(20.0, min(W, 2400))
    T = max(0.5, min(T, 300))
    prompt = (body.get("prompt") or "").strip()
    r = mc.route_by_hint(mat, L, W, T, prompt)
    # 工序链里每步都带一个 kind，前端据此画刀
    for s in r["steps"]:
        s["kind"] = mc.PROCS.get(s.get("proc"), {}).get("kind", "mill")
    r["ok"] = True
    r["prompt"] = prompt
    return r


@router.get("/check")
def check(mat: str = "wood_pine", proc: str = "cnc_face"):
    return {"ok": True, **mc.feasibility(mat, proc)}


@router.post("/path")
def path(body: dict):
    """返回刀路：单位 mm，Z 是刀尖到毛坯顶面的深度（正数 = 往下切）。"""
    mat = body.get("mat") or "wood_pine"
    proc = body.get("proc") or "cnc_face"
    try:
        L = float(body.get("L") or 600)
        W = float(body.get("W") or 400)
        T = float(body.get("T") or 20)
    except Exception:
        return {"ok": False, "error": "bad_size"}
    dia = float(body.get("dia") or 12)
    ae = float(body.get("ae") or dia * 0.7)
    ap = float(body.get("ap") or 1.0)
    depth = float(body.get("depth") or T)

    pts = []          # [x, y, z] mm
    kind = mc.PROCS.get(proc, {}).get("kind", "mill")

    if proc in ("cnc_face", "cnc_profile"):
        # 平行往复：行距 ae，行间抬刀再落刀（真实机床也这么走）
        y = -W / 2 + ae / 2
        zig = True
        z = 0.0
        while z < depth - 1e-6:
            z = min(z + ap, depth)
            y = -W / 2 + ae / 2
            zig = True
            while y <= W / 2 + 1e-6:
                pts.append([(-L / 2 if zig else L / 2), round(y, 2), round(-z, 3)])
                pts.append([(L / 2 if zig else -L / 2), round(y, 2), round(-z, 3)])
                y += ae
                zig = not zig
            pts.append([pts[-1][0], pts[-1][1], 2.0])       # 退刀抬到 +2 mm
        n_layers = max(1, int(math.ceil(depth / ap)))
        return {"ok": True, "proc": proc, "kind": kind, "points": pts,
                "layers": n_layers, "ap": ap, "ae": ae, "dia": dia,
                "depth": depth, "size": [L, W, T]}

    if proc == "cnc_slot":
        y = 0.0
        z = 0.0
        while z < depth - 1e-6:
            z = min(z + ap, depth)
            pts.append([-L / 2, y, round(-z, 3)])
            for i in range(1, 21):
                pts.append([round(-L / 2 + L * i / 20.0, 2), y, round(-z, 3)])
            pts.append([pts[-1][0], y, 2.0])
        return {"ok": True, "proc": proc, "kind": kind, "points": pts,
                "slot_w": dia, "ap": ap, "depth": depth, "size": [L, W, T]}

    if proc == "cnc_drill":
        holes = []
        r = min(L, W) * 0.15
        for a in (0, 90, 180, 270):
            holes.append([round(math.cos(math.radians(a)) * r, 2),
                          round(math.sin(math.radians(a)) * r, 2)])
        for hx, hy in holes:
            pts.append([hx, hy, 2.0])                        # 快移到孔位上方
            z = 0.0
            step = min(2.0, depth / 4 or 2.0)
            while z < depth - 1e-6:
                z = min(z + step, depth)
                pts.append([hx, hy, round(-z, 3)])
                if depth / dia > 4 and z < depth - 1e-6:
                    pts.append([hx, hy, 2.0])                # 啄钻退刀排屑
            pts.append([hx, hy, 2.0])
        return {"ok": True, "proc": proc, "kind": kind, "points": pts,
                "holes": holes, "dia": dia, "depth": depth, "size": [L, W, T]}

    if kind in ("saw", "laser", "waterjet", "edm"):
        # 沿中线切穿：从 -L/2 走到 +L/2，最后一层到底
        pts.append([-L / 2 - 20, 0, 2.0])
        pts.append([-L / 2, 0, -min(depth, T)])
        for i in range(1, 31):
            pts.append([round(-L / 2 + (L + 20) * i / 30.0, 2), 0, -min(depth, T)])
        pts.append([L / 2 + 20, 0, 2.0])
        return {"ok": True, "proc": proc, "kind": kind, "points": pts,
                "kerf": dia, "size": [L, W, T]}

    if kind == "carve":
        # 逐行扫描（真实雕刻就是行距 0.15–0.4 mm 的扫描）。
        # 刻的是"文字块"，不是整块板：取中间 L/2 × W/4 的区域，和工序链里的估算口径一致。
        aw, ah = L * 0.5, W * 0.25
        z = -min(depth, 1.5)
        row = 1.0
        x0, x1 = -aw / 2, aw / 2
        y0, y1 = -ah / 2, ah / 2
        pts.append([x0, y0, 2.0])
        y = y0
        zig = True
        while y <= y1:
            pts.append([(x0 if zig else x1), round(y, 2), round(z, 3)])
            pts.append([(x1 if zig else x0), round(y, 2), round(z, 3)])
            y += row
            zig = not zig
        pts.append([pts[-1][0], pts[-1][1], 2.0])
        return {"ok": True, "proc": proc, "kind": kind, "points": pts,
                "row": row, "depth": -z, "area": [aw, ah], "size": [L, W, T]}

    if kind == "sanding":
        z = 0.0
        y = -W / 2
        zig = True
        while y <= W / 2:
            pts.append([(-L / 2 if zig else L / 2), round(y, 2), 0.0])
            pts.append([(L / 2 if zig else -L / 2), round(y, 2), 0.0])
            y += max(dia, 20)
            zig = not zig
        return {"ok": True, "proc": proc, "kind": kind, "points": pts, "size": [L, W, T]}

    return {"ok": False, "error": "no_path", "detail": "这种工艺没有刀路（例如折弯、车削）"}
