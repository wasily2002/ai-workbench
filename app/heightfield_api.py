"""星球高程场瓦片：引擎侧生成的高程数据，前端按视距取不同密度。

为什么需要它
------------
前端 `hud/universe3d.html` 早前用「20 km 波长的程序噪声」当山，中高度（10–45 km）
看下去整颗星球就是一层绿缓坡，湖岸也是网格折线。这一层把地形高度变成**服务端生成、
可缓存、可分级**的高程场：

- 同一颗星球（同一个 seed + 参数）在所有客户端拿到的是**同一份高度数据**；
- 请求可以带更大的 `res` / `span` 取更细的高程，算力越多、细节越多；
- 结果落盘缓存（`~/.ai-workbench/heightcache`），同一 key 只算一次。

接口
----
`GET /api/worlds/{world_id}/heightfield`

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `span` | 2000000 | 覆盖边长（米），以 (cx, cz) 为中心 |
| `res` | 257 | 每边采样点数（16..1024），越大越细 |
| `cx` / `cz` | 0 | 中心坐标（米，与前端局部坐标一致） |
| `relief` | 2300 | 起伏标尺（米），前端按星球半径给 `clamp(R/900, 900, 4200)` |
| `seed` | 1 | 星球种子 |
| `format` | bin | `bin` = uint16 小端原始网格；`json` = 同数据的数值预览（调试用） |

`bin` 的每个采样是 `((h / relief) + 1) / 2` 量化到 0..65535，前端解码后乘回 `relief`
就得到相对城区的起伏（米，均值≈0）。响应头 `X-HF-Meta` 回带 res/span/cx/cz/relief/seed
与真实最小/最大值，前端据此做双线性采样。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

router = APIRouter()

MAX_RES = 1024
MAX_SPAN = 4_000_000.0
MASK64 = (1 << 64) - 1


# ---------- 噪声（与前端 ridged/fbm 同构，只是换成整数哈希保证跨进程稳定） ----------

def _hash2(i: int, j: int, seed: int) -> float:
    n = (i * 374761393 + j * 668265263 + seed * 1442695040888963407) & MASK64
    n = ((n ^ (n >> 13)) * 1274126177) & MASK64
    n = n ^ (n >> 16)
    return (n & 0xFFFFFF) / float(0xFFFFFF)


def _smooth(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _vnoise(x: float, z: float, seed: int) -> float:
    x0, z0 = math.floor(x), math.floor(z)
    fx, fz = _smooth(x - x0), _smooth(z - z0)
    a = _hash2(int(x0), int(z0), seed)
    b = _hash2(int(x0) + 1, int(z0), seed)
    c = _hash2(int(x0), int(z0) + 1, seed)
    d = _hash2(int(x0) + 1, int(z0) + 1, seed)
    return (a + (b - a) * fx) + ((c + (d - c) * fx) - (a + (b - a) * fx)) * fz


def _fbm(x: float, z: float, seed: int, octaves: int, gain: float = 0.52, lac: float = 2.1) -> float:
    amp, freq, total, norm = 1.0, 1.0, 0.0, 0.0
    for _ in range(octaves):
        total += amp * _vnoise(x * freq, z * freq, seed)
        norm += amp
        amp *= gain
        freq *= lac
    return total / norm if norm else 0.0


def _ridged(x: float, z: float, seed: int, octaves: int) -> float:
    amp, freq, total, norm = 1.0, 1.0, 0.0, 0.0
    for _ in range(octaves):
        v = _fbm(x * freq, z * freq, seed, 2)
        total += amp * (1.0 - abs(v * 2.0 - 1.0))
        norm += amp
        amp *= 0.52
        freq *= 2.1
    return total / norm if norm else 0.0


def height_at(x: float, z: float, seed: int, relief: float) -> float:
    """相对城区的地形起伏（米，均值≈0）。

    和前端 `terrainBase()` 的公式一一对应：60 km 大脊 + 12 km 支脉 + 3 km 破碎丘，
    最后减 1.42 把分布重新居中（否则整片星球平均抬升 600+ m、满屏积雪）。
    """
    rr = _ridged(x / 60000.0, z / 60000.0, seed, 4)
    rm = _ridged(x / 12000.0, z / 12000.0, seed + 991, 3)
    rs = _fbm(x / 3000.0, z / 3000.0, seed + 991, 3)
    return relief * (1.55 * rr + 0.75 * rm + 0.30 * (rs - 0.5) * 2.0 - 1.42)


# ---------- 网格生成与缓存 ----------

def _cache_dir() -> Path:
    base = os.environ.get("AI_WORKBENCH_CACHE") or (Path.home() / ".ai-workbench")
    d = Path(base) / "heightcache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_key(world_id: str, span: float, res: int, cx: float, cz: float, relief: float, seed: int) -> str:
    raw = f"{world_id}|{span:.3f}|{res}|{cx:.3f}|{cz:.3f}|{relief:.3f}|{seed}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def build_grid(span: float, res: int, cx: float, cz: float, relief: float, seed: int) -> bytes:
    """返回 res*res 个 uint16 小端采样（行主序，z 从 -span/2 到 +span/2）。"""
    step = span / (res - 1)
    x0 = cx - span / 2.0
    z0 = cz - span / 2.0
    out = bytearray(res * res * 2)
    o = 0
    for j in range(res):
        z = z0 + j * step
        for i in range(res):
            x = x0 + i * step
            h = height_at(x, z, seed, relief)
            v = (h / relief) * 0.5 + 0.5
            v = 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)
            out[o] = int(v * 65535.0 + 0.5) & 0xFF
            out[o + 1] = (int(v * 65535.0 + 0.5) >> 8) & 0xFF
            o += 2
    return bytes(out)


@lru_cache(maxsize=32)
def _grid_cached(key: str, span: float, res: int, cx: float, cz: float, relief: float, seed: int) -> bytes:
    path = _cache_dir() / f"{key}.bin"
    if path.exists():
        try:
            return path.read_bytes()
        except OSError:
            pass
    data = build_grid(span, res, cx, cz, relief, seed)
    try:
        path.write_bytes(data)
    except OSError:
        pass
    return data


@router.get("/api/worlds/{world_id}/heightfield")
def heightfield(
    world_id: str,
    span: float = Query(2_000_000.0, gt=1000.0, le=MAX_SPAN),
    res: int = Query(257, ge=16, le=MAX_RES),
    cx: float = 0.0,
    cz: float = 0.0,
    relief: float = Query(2300.0, ge=100.0, le=20000.0),
    seed: int = 1,
    format: str = "bin",
):
    """星球高程场瓦片。同一组参数只生成一次，之后直接读盘缓存。"""
    if not world_id or len(world_id) > 200:
        raise HTTPException(400, "world_id_invalid")
    key = _cache_key(world_id, span, res, cx, cz, relief, seed)
    data = _grid_cached(key, span, res, cx, cz, relief, seed)

    peak = 0
    if data:
        # 采样一次极值给前端做量程校验（65535 对应 +relief）
        vals = struct.unpack_from("<%dH" % (res * res), data)
        peak = max(vals)
    meta = {
        "world_id": world_id,
        "res": res,
        "span": span,
        "cx": cx,
        "cz": cz,
        "relief": relief,
        "seed": seed,
        "cache": key,
        "max_q": peak,
        "codes": "uint16-le, row-major, value=((h/relief)+1)/2*65535",
    }
    if format == "json":
        vals = struct.unpack_from("<%dH" % (res * res), data)
        return {"meta": meta, "data": list(vals)}
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "X-HF-Meta": json.dumps(meta, ensure_ascii=False),
            "Cache-Control": "public, max-age=3600",
        },
    )


@router.get("/api/worlds/{world_id}/heightfield/info")
def heightfield_info(world_id: str, span: float = 2_000_000.0, res: int = 257,
                     relief: float = 2300.0, seed: int = 1):
    """只取元信息，不传数据：前端可用它先决定要哪一级密度。"""
    key = _cache_key(world_id, span, res, 0.0, 0.0, relief, seed)
    path = _cache_dir() / f"{key}.bin"
    return {"world_id": world_id, "res": res, "span": span, "relief": relief,
            "seed": seed, "cache": key, "cached": path.exists(),
            "cached_bytes": path.stat().st_size if path.exists() else 0}
