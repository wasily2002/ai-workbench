"""真实物理参数接口（R147）。

路由（都挂在 /api/physics 下，与 R65 的 scenes 并存）
------------------------------------------------------
GET /api/physics/constants              全部常量分组（基本常数/地球/ISA/天体/材料/接触/滚动/光学/水/空气）
GET /api/physics/constants/{group}      单组（页面按需展开，避免一次拉全）
GET /api/physics/celestial              天体表（含用 GM/R² 复算的 g 作对照）
GET /api/physics/celestial/{name}       单个天体
GET /api/physics/atmosphere?h=1000      某高度的 ISA 大气（温度/压力/密度/声速），>86 km 返回 404
GET /api/physics/derive?planet=mars     派生量：跳高、1 m/10 m 落地时间、声速、标高、终端速度、影子
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import physics_constants as pc

router = APIRouter(prefix="/api/physics", tags=["physics-constants"])


@router.get("/constants")
def get_constants():
    return pc.groups()


@router.get("/constants/{group}")
def get_constant_group(group: str):
    g = pc.groups()
    if group not in g:
        raise HTTPException(404, f"unknown_group:{group}")
    return {"group": group, "data": g[group]}


@router.get("/celestial")
def get_celestial():
    out = []
    for k in pc.CELESTIAL:
        try:
            out.append(pc.celestial(k))
        except ValueError:
            continue
    return {"count": len(out), "celestial": out}


@router.get("/celestial/{name}")
def get_celestial_one(name: str):
    try:
        return pc.celestial(name)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.get("/atmosphere")
def get_atmosphere(h: float = 0.0):
    r = pc.isa_at(h)
    if r is None:
        # 刻意不返回外推值：ISA 只到 84.852 km，再往上要用 NRLMSISE 这类经验模型
        raise HTTPException(404, "above_isa_top(84852m)_use_empirical_model")
    return r


@router.get("/derive")
def get_derive(planet: str = "earth", sun_alt: float = 40.0,
               h: float = 1.7, lat: float = 23.0):
    try:
        return pc.derive(planet, sun_alt_deg=sun_alt, object_h_m=h, lat_deg=lat)
    except ValueError as e:
        raise HTTPException(404, str(e))
