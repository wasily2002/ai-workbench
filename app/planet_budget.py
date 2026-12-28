"""星球容量预算：把「我的星球」的尺寸约束到本机真实能力。

口径（全部真实单位，不做视觉缩放）：
- 星球是球面，面积 A = 4πR²（m²）；地表按 `cell_m` 网格切分，单元数 N = A / cell_m²。
- 存储：N × bytes_per_cell × (1 + 1/4 + 1/16 + …) —— 四级 LOD 金字塔，总系数 4/3。
- 算力：cell 更新/秒。需求 = 渲染活跃单元 × 60fps + 全局模拟单元 / sim_period。
  · 活跃单元 = 视域圆面积 π·view² / cell²（只看身边，与星球总大小无关）；
  · 全局模拟单元 = N / sim_period（持久世界要持续 tick 全表，随 R² 增长）。
- 带宽：需求 = 流式加载（行走速度 / cell × bytes × 预读秒数）+ 变更同步
  （N / sim_period × bytes × 2% 变更率 × 8）+ 对外服务访客（同上 × 访客数）。
- 可用容量 = 本机实测（磁盘可用 × 0.5 预留 / 实测 cell 吞吐 × 0.6 余量 / 声明上行带宽）
  + 外部容量源（云扩展包、联邦节点；按 availability 与是否验证打折）。

三者任一不满足即为「超出自身能力」，不允许保存 —— 这正是用户要的硬约束：
不能声称一颗比本机磁盘还大的星球。要更大，只能真的加容量（买云包 / 拉联邦节点）。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone

BYTES_PER_CELL = 64          # 每单元：高程 f32 + 材质索引 u8 + 湿度/温度/粗糙度 f32 + 保护位
PYRAMID = 4.0 / 3.0          # LOD 金字塔总系数（1 + 1/4 + 1/16 + ...）
VIEW_DISTANCE_M = 2000.0     # 视域半径 2 km
SIM_PERIOD_S = 600.0         # 全局模拟周期：每单元 10 分钟 tick 一次
STREAM_SPEED_MPS = 30.0      # 沿线流式加载的移动速度
LOOKAHEAD_S = 4.0            # 预读 4 秒
CHANGE_RATIO = 0.02          # 每个模拟周期只有 2% 单元发生变更需要同步
SERVED_VISITORS = 4          # 默认对外同时服务 4 个访客
DISK_RESERVE = 0.5           # 磁盘只用一半（另一半留给索引/缓存/系统）
COMPUTE_HEADROOM = 0.6       # 本机算力只用 60%
FEDERATED_USE = 0.6          # 已验证联邦节点按 60% 计入
UNVERIFIED_USE = 0.35        # 未验证节点按 35% 计入（可能掉线）
MIN_RADIUS_M = 500.0
MAX_RADIUS_M = 6_371_008.8   # 地球平均半径，物理上不设更小限制
CELL_CHOICES = (10000.0, 5000.0, 2000.0, 1000.0, 500.0, 250.0, 100.0, 50.0, 10.0)

DEFAULT_APPEARANCE = {
    "hue": 205, "sat": 0.62, "atmo": 0.55, "clouds": 0.35,
    "rings": False, "ice": 0.25, "roughness": 0.5, "seed": 7,
}
APPEARANCE_RANGES = {
    "hue": (0, 360), "sat": (0.0, 1.0), "atmo": (0.0, 1.0), "clouds": (0.0, 1.0),
    "ice": (0.0, 1.0), "roughness": (0.0, 1.0), "seed": (1, 9999),
}

# 容量扩展包：价格单位为分（本机沙箱记账，不接真实支付通道）
PACKS = {
    "storage_100": {"kind": "storage", "storage_bytes": 100 * 1024 ** 3,
                    "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 1200,
                    "name": "云存储 100 GB", "days": 30},
    "storage_1000": {"kind": "storage", "storage_bytes": 1000 * 1024 ** 3,
                     "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 9900,
                     "name": "云存储 1 TB", "days": 30},
    "storage_100000": {"kind": "storage", "storage_bytes": 100000 * 1024 ** 3,
                       "cells_per_sec": 0, "uplink_mbps": 0, "price_cents": 890000,
                       "name": "云存储 100 TB", "days": 30},
    "compute_2e7": {"kind": "compute", "storage_bytes": 0,
                    "cells_per_sec": 2e7, "uplink_mbps": 0, "price_cents": 3900,
                    "name": "云算力 2×10⁷ cell/s", "days": 30},
    "compute_1e10": {"kind": "compute", "storage_bytes": 0,
                     "cells_per_sec": 1e10, "uplink_mbps": 0, "price_cents": 199000,
                     "name": "云算力 1×10¹⁰ cell/s", "days": 30},
    "uplink_200": {"kind": "bandwidth", "storage_bytes": 0,
                   "cells_per_sec": 0, "uplink_mbps": 200.0, "price_cents": 2900,
                   "name": "云带宽 200 Mbit/s", "days": 30},
    "uplink_10000": {"kind": "bandwidth", "storage_bytes": 0,
                     "cells_per_sec": 0, "uplink_mbps": 10000.0, "price_cents": 129000,
                     "name": "云带宽 10 Gbit/s", "days": 30},
}

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}
_CACHE_TTL = 300.0


# ---------------------------------------------------------------- 实测本机能力

def _bench_cells_per_sec() -> float:
    """用真实的地表 tick 运算测「每秒能更新多少个 cell」。

    算法与世界上真正跑的一步一致：高程松弛 + 湿度扩散 + 温度平均（float32 逐单元）。
    取 5 次的中位数：单次测量会被其它进程抢占 CPU，抖动能到几倍，中位数才稳。
    """
    try:
        import numpy as np
    except Exception:
        return 2.0e6
    n = 300_000
    h = np.random.rand(n).astype(np.float32)
    m = np.random.rand(n).astype(np.float32)
    t = np.random.rand(n).astype(np.float32)
    rates = []
    for _ in range(5):
        iters = 20
        t0 = time.perf_counter()
        for _ in range(iters):
            h = h * np.float32(0.98) + np.float32(0.02)
            m = m * np.float32(0.90) + h * np.float32(0.10)
            t = (h + m) * np.float32(0.5)
            np.clip(t, 0.0, 1.0, out=t)
        dt = time.perf_counter() - t0
        if dt > 0:
            rates.append((n * iters) / dt)
    if not rates:
        return 2.0e6
    rates.sort()
    return float(rates[len(rates) // 2])


def _bench_disk_mbps(sample_dir: str | None = None) -> float:
    """实测顺序读吞吐（32 MB 临时文件）。没有可写目录时返回 0（表示未测）。"""
    d = sample_dir or os.environ.get("WORKBENCH_WORKSPACE") or os.getcwd()
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "_planet_budget_probe.bin")
        chunk = b"\0" * (1024 * 1024)
        with open(p, "wb") as f:
            for _ in range(32):
                f.write(chunk)
        total = 0
        t0 = time.perf_counter()
        with open(p, "rb") as f:
            while True:
                b = f.read(1024 * 1024)
                if not b:
                    break
                total += len(b)
        dt = time.perf_counter() - t0
        try:
            os.remove(p)
        except Exception:
            pass
        return round(total / (1024 ** 2) / dt, 1) if dt > 0 else 0.0
    except Exception:
        return 0.0


def measure_local(force: bool = False, sample_dir: str | None = None) -> dict:
    """本机真实能力实测（带 300s 缓存）。所有字段标注 measured / declared。"""
    with _lock:
        if not force and _cache["data"] and (time.time() - _cache["at"]) < _CACHE_TTL:
            return _cache["data"]
    root = os.environ.get("WORKBENCH_WORKSPACE") or os.getcwd()
    probe = sample_dir or root
    try:
        du = shutil.disk_usage(probe)
        disk_free, disk_total = int(du.free), int(du.total)
    except Exception:
        disk_free = disk_total = 0
    ram_total = ram_avail = 0
    cores = os.cpu_count() or 1
    try:
        import psutil
        vm = psutil.virtual_memory()
        ram_total, ram_avail = int(vm.total), int(vm.available)
        cores = psutil.cpu_count(logical=True) or cores
    except Exception:
        pass
    cells = _bench_cells_per_sec()
    disk_mbps = _bench_disk_mbps(probe)
    # 上行带宽无法在不打扰用户的前提下可靠实测（会占用真实出口），按声明值计入并明确标注
    try:
        uplink = float(os.environ.get("WB_PLANET_UPLINK_MBPS", "20") or 20)
    except Exception:
        uplink = 20.0
    data = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "probe_dir": probe,
        "disk_free_bytes": disk_free,
        "disk_total_bytes": disk_total,
        "disk_read_mbps": disk_mbps,
        "ram_total_bytes": ram_total,
        "ram_available_bytes": ram_avail,
        "cpu_cores": cores,
        "cell_ops_per_sec": round(cells, 0),
        "uplink_mbps": uplink,
        "uplink_source": "declared" if not os.environ.get("WB_PLANET_UPLINK_MBPS") else "env",
        "notes": [
            "磁盘可用量、磁盘读吞吐、CPU cell 吞吐、内存为实测",
            "上行带宽为声明值（实测会占用真实出口），可用 WB_PLANET_UPLINK_MBPS 覆盖",
        ],
    }
    with _lock:
        _cache["at"] = time.time()
        _cache["data"] = data
    return data


# ---------------------------------------------------------------- 需求模型

def cells_for(radius_m: float, cell_m: float) -> float:
    return 4.0 * math.pi * (radius_m ** 2) / (cell_m ** 2)


def requirements(radius_m: float, cell_m: float, bytes_per_cell: int = BYTES_PER_CELL,
                 sim_period_s: float = SIM_PERIOD_S) -> dict:
    """给定半径与网格尺寸，算真实需求（字节 / cell per s / Mbit per s）。"""
    n = cells_for(radius_m, cell_m)
    storage = n * bytes_per_cell * PYRAMID
    active = math.pi * (VIEW_DISTANCE_M ** 2) / (cell_m ** 2)
    render_ops = active * 60.0
    sim_ops = n / sim_period_s
    compute = render_ops + sim_ops
    stream_bytes_s = (STREAM_SPEED_MPS / cell_m) * bytes_per_cell * LOOKAHEAD_S
    sync_bytes_s = (n / sim_period_s) * bytes_per_cell * CHANGE_RATIO
    bandwidth_mbps = (stream_bytes_s * (1 + SERVED_VISITORS) + sync_bytes_s) * 8 / 1e6
    return {
        "radius_m": radius_m,
        "cell_m": cell_m,
        "surface_m2": 4.0 * math.pi * radius_m ** 2,
        "cells": n,
        "active_cells": active,
        "storage_bytes": storage,
        "storage_gb": storage / 1024 ** 3,
        "compute_cells_per_sec": compute,
        "render_cells_per_sec": render_ops,
        "sim_cells_per_sec": sim_ops,
        "bandwidth_mbps": bandwidth_mbps,
        "stream_bytes_s": stream_bytes_s,
        "sync_bytes_s": sync_bytes_s,
    }


def effective_sources(conn, now: str | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM planet_capacity_sources ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("expires_at") and str(d["expires_at"]) <= now:
            d["expired"] = True
            d["usable_storage_bytes"] = 0
            d["usable_cells_per_sec"] = 0.0
            d["usable_uplink_mbps"] = 0.0
            out.append(d)
            continue
        if d.get("kind") == "cloud":
            # 云扩展包按购买的 SLA 计（availability 由包本身给出，默认 1.0），不打联邦折扣
            k = float(d.get("availability") or 1.0)
        else:
            k = FEDERATED_USE if d.get("verified") else UNVERIFIED_USE
            k *= float(d.get("availability") or 0.0)
        d["expired"] = False
        d["usable_storage_bytes"] = float(d.get("storage_bytes") or 0) * k
        d["usable_cells_per_sec"] = float(d.get("cells_per_sec") or 0) * k
        d["usable_uplink_mbps"] = float(d.get("uplink_mbps") or 0) * k
        out.append(d)
    return out


def capacity(conn, force_measure: bool = False) -> dict:
    """聚合可用容量：本机实测 + 外部容量源（打折后）。"""
    local = measure_local(force=force_measure)
    srcs = effective_sources(conn)
    storage = local["disk_free_bytes"] * DISK_RESERVE + sum(s["usable_storage_bytes"] for s in srcs)
    compute = local["cell_ops_per_sec"] * COMPUTE_HEADROOM + sum(s["usable_cells_per_sec"] for s in srcs)
    uplink = local["uplink_mbps"] + sum(s["usable_uplink_mbps"] for s in srcs)
    return {
        "local": local,
        "sources": srcs,
        "storage_bytes": storage,
        "storage_gb": storage / 1024 ** 3,
        "compute_cells_per_sec": compute,
        "uplink_mbps": uplink,
        "local_only": {
            "storage_bytes": local["disk_free_bytes"] * DISK_RESERVE,
            "compute_cells_per_sec": local["cell_ops_per_sec"] * COMPUTE_HEADROOM,
            "uplink_mbps": local["uplink_mbps"],
        },
    }


def ceilings(caps: dict, cell_m: float, bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    """在给定网格尺寸下，各维度允许的最大半径（m），取最小值为硬上限。"""
    # 存储：N·b·4/3 = S → N = S·3/(4b) → R = sqrt(N·c²/(4π))
    n_storage = caps["storage_bytes"] * 3.0 / (4.0 * bytes_per_cell)
    r_storage = math.sqrt(max(n_storage, 0) * cell_m ** 2 / (4.0 * math.pi))
    # 算力：active·60 + N/period = C → N = (C - active·60)·period
    active = math.pi * VIEW_DISTANCE_M ** 2 / cell_m ** 2
    n_compute = max((caps["compute_cells_per_sec"] - active * 60.0) * SIM_PERIOD_S, 0)
    r_compute = math.sqrt(n_compute * cell_m ** 2 / (4.0 * math.pi))
    # 带宽：(stream·(1+v) + N/period·b·2%)·8/1e6 = B → N 上限
    stream = (STREAM_SPEED_MPS / cell_m) * bytes_per_cell * LOOKAHEAD_S
    per_mbps_bytes = 1e6 / 8
    budget_bytes = caps["uplink_mbps"] * per_mbps_bytes - stream * (1 + SERVED_VISITORS)
    n_band = max(budget_bytes / (bytes_per_cell * CHANGE_RATIO) * SIM_PERIOD_S, 0)
    r_band = math.sqrt(n_band * cell_m ** 2 / (4.0 * math.pi))
    order = [("storage", r_storage), ("compute", r_compute), ("bandwidth", r_band)]
    binding = min(order, key=lambda kv: kv[1])
    return {
        "cell_m": cell_m,
        "max_radius_m": min(max(binding[1], 0.0), MAX_RADIUS_M),
        "max_radius_km": min(max(binding[1], 0.0), MAX_RADIUS_M) / 1000.0,
        "binding": binding[0],
        "per_dim": {k: v for k, v in order},
    }


def evaluate(radius_m: float, cell_m: float, caps: dict,
             bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    """校验一个规格是否在本机能力内；失败时给出缺口与最小补救。"""
    req = requirements(radius_m, cell_m, bytes_per_cell)
    dims = {
        "storage": {
            "label": "存储", "need": req["storage_bytes"], "cap": caps["storage_bytes"],
            "unit": "bytes",
            "shortfall": max(req["storage_bytes"] - caps["storage_bytes"], 0.0),
        },
        "compute": {
            "label": "算力", "need": req["compute_cells_per_sec"],
            "cap": caps["compute_cells_per_sec"], "unit": "cell/s",
            "shortfall": max(req["compute_cells_per_sec"] - caps["compute_cells_per_sec"], 0.0),
        },
        "bandwidth": {
            "label": "带宽", "need": req["bandwidth_mbps"], "cap": caps["uplink_mbps"],
            "unit": "Mbit/s",
            "shortfall": max(req["bandwidth_mbps"] - caps["uplink_mbps"], 0.0),
        },
    }
    failing = [k for k, d in dims.items() if d["shortfall"] > 0]
    for d in dims.values():
        d["ratio"] = (d["need"] / d["cap"]) if d["cap"] > 0 else None
        d["ok"] = d["shortfall"] <= 0
    cem = ceilings(caps, cell_m, bytes_per_cell)
    return {
        "req": req,
        "dims": dims,
        "ok": not failing,
        "failing": failing,
        "binding": (max(failing, key=lambda k: dims[k]["shortfall"] / (dims[k]["cap"] or 1))
                    if failing else None),
        "max_radius_m": cem["max_radius_m"],
        "max_radius_km": cem["max_radius_km"],
        "ceiling_binding": cem["binding"],
        "headroom": {"radius_m": cem["max_radius_m"] - radius_m},
    }


def remedy(eval_res: dict) -> list[dict]:
    """缺口 → 需要买什么/拉什么，用真实差额算数量，不凑整夸大。

    量级大时切到大包装（100 TB / 1×10¹⁰ cell·s⁻¹ / 10 Gbit·s⁻¹），
    避免出现「1 TB 包 ×406」这种没法下单的清单。
    """
    out = []
    d = eval_res["dims"]
    if d["storage"]["shortfall"] > 0:
        gb = d["storage"]["shortfall"] / 1024 ** 3
        pack = "storage_100000" if gb > 20000 else "storage_1000"
        unit = PACKS[pack]["storage_bytes"] / 1024 ** 3
        out.append({"dim": "storage", "need_gb": round(gb, 1),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(gb / unit))}],
                    "text": f"再补 {gb:.1f} GB 存储"})
    if d["compute"]["shortfall"] > 0:
        ops = d["compute"]["shortfall"]
        pack = "compute_1e10" if ops > 4e8 else "compute_2e7"
        unit = PACKS[pack]["cells_per_sec"]
        out.append({"dim": "compute", "need_cells_per_sec": round(ops, 0),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(ops / unit))}],
                    "text": f"再补 {ops/1e6:.1f}×10⁶ cell/s 算力"})
    if d["bandwidth"]["shortfall"] > 0:
        mb = d["bandwidth"]["shortfall"]
        pack = "uplink_10000" if mb > 4000 else "uplink_200"
        unit = PACKS[pack]["uplink_mbps"]
        out.append({"dim": "bandwidth", "need_mbps": round(mb, 1),
                    "packs": [{"pack": pack, "count": max(1, math.ceil(mb / unit))}],
                    "text": f"再补 {mb:.1f} Mbit/s 上行带宽"})
    return out


def suggest_packs(dims: dict) -> list[dict]:
    """按差额推荐扩容包（返回带价格的清单，供 UI 直接下单）。

    `dims` 可以只含失败的维度（部分字典），缺的维度按 0 缺口处理。
    """
    full = dict(dims or {})
    for k in ("storage", "compute", "bandwidth"):
        full.setdefault(k, {"shortfall": 0.0})
    out = []
    for item in remedy({"dims": full}):
        for p in item["packs"]:
            meta = PACKS.get(p["pack"], {})
            out.append({"pack": p["pack"], "count": p["count"], "name": meta.get("name"),
                        "price_cents": meta.get("price_cents", 0) * p["count"],
                        "unit_cents": meta.get("price_cents", 0)})
    return out


# ---------------------------------------------------------------- 规格与外观

def normalize_appearance(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(DEFAULT_APPEARANCE)
    for k, (lo, hi) in APPEARANCE_RANGES.items():
        if k not in raw:
            continue
        try:
            v = float(raw[k])
        except Exception:
            continue
        out[k] = int(round(max(lo, min(hi, v)))) if k in ("hue", "seed") else round(max(lo, min(hi, v)), 3)
    if isinstance(raw.get("rings"), bool):
        out["rings"] = raw["rings"]
    return out


def get_spec(conn, world_id: str) -> dict:
    row = conn.execute("SELECT * FROM planet_specs WHERE world_id=?", (world_id,)).fetchone()
    if not row:
        return {
            "world_id": world_id, "radius_m": 800_000.0, "cell_m": 1000.0,
            "bytes_per_cell": BYTES_PER_CELL, "appearance": dict(DEFAULT_APPEARANCE),
            "version": 0, "custom": False, "updated_at": None, "updated_by": None,
        }
    d = dict(row)
    d["appearance"] = normalize_appearance(d.get("appearance_json"))
    d["custom"] = True
    d.pop("appearance_json", None)
    return d


def save_spec(conn, world_id: str, radius_m: float, cell_m: float,
              appearance: dict, user_id: int, bytes_per_cell: int = BYTES_PER_CELL) -> dict:
    app = normalize_appearance(appearance)
    cur = get_spec(conn, world_id)
    ver = int(cur.get("version") or 0) + 1
    conn.execute(
        """INSERT INTO planet_specs(world_id, radius_m, cell_m, bytes_per_cell,
             appearance_json, version, updated_by, updated_at)
           VALUES(?,?,?,?,?,?,?,datetime('now'))
           ON CONFLICT(world_id) DO UPDATE SET
             radius_m=excluded.radius_m, cell_m=excluded.cell_m,
             bytes_per_cell=excluded.bytes_per_cell, appearance_json=excluded.appearance_json,
             version=planet_specs.version+1, updated_by=excluded.updated_by,
             updated_at=datetime('now')""",
        (world_id, float(radius_m), float(cell_m), int(bytes_per_cell),
         json.dumps(app, ensure_ascii=False), ver, str(user_id)))
    conn.commit()
    return get_spec(conn, world_id)


def world_owner(conn, world_id: str) -> int | None:
    try:
        row = conn.execute(
            "SELECT user_id FROM world_members WHERE world_id=? AND role='owner'", (world_id,)).fetchone()
        if row and row["user_id"]:
            return int(row["user_id"])
        row = conn.execute("SELECT created_by FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if row and row["created_by"]:
            return int(row["created_by"])
    except Exception:
        pass
    return None


def snapshot(conn, caps: dict) -> None:
    try:
        conn.execute(
            "INSERT INTO planet_capacity_snapshots(local_json, total_json) VALUES(?,?)",
            (json.dumps(caps["local"], ensure_ascii=False),
             json.dumps({"storage_bytes": caps["storage_bytes"],
                         "compute_cells_per_sec": caps["compute_cells_per_sec"],
                         "uplink_mbps": caps["uplink_mbps"]}, ensure_ascii=False)))
        conn.commit()
    except Exception:
        pass
