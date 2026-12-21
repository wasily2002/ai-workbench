"""宏观 ↔ 中观 的地理换算（R41）。

游戏引擎里的地表是「以城市锚点为原点的米制平面」（x 向东、z 向南为负）。
真实经纬是球面。两者之间需要一套**可逆、可复算**的换算，否则
「星图里点一栋楼 → 进这栋楼的室内」就只是换个页面，而不是同一个坐标。

约定：
    1° 纬度 = 2πR/360 米
    1° 经度 = 上述 × cos(lat0)
    x_m 向东为正；z_m 向北为正（与 three.js 的 -z 对齐：世界坐标 z 增大是往南，
    所以调用方传 z_m 时应传 -world_z）。

这套近似在城市尺度（±50 km）误差 < 0.1%，够用；不冒充大地测量。
"""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0
# 地球量级才算「这栋楼在地球上某个经纬」，小行星不假装
EARTH_SCALE_KM = 5000.0
DEFAULT_ANCHOR = {"name": "惠州", "lat": 23.1115, "lon": 114.4152}


def m_per_deg(lat_deg: float, radius_km: float = EARTH_RADIUS_KM) -> tuple[float, float]:
    """返回 (每度纬度的米数, 每度经度的米数)。"""
    per_lat = 2 * math.pi * radius_km * 1000.0 / 360.0
    return per_lat, per_lat * math.cos(math.radians(lat_deg))


def offset_to_geo(lat0: float, lon0: float, dx_m: float, dz_m: float,
                  radius_km: float = EARTH_RADIUS_KM) -> dict:
    """局部米制偏移（东 +x、北 +z）→ 经纬度。"""
    per_lat, per_lon = m_per_deg(lat0, radius_km)
    return {"lat": round(lat0 + dz_m / per_lat, 7), "lon": round(lon0 + dx_m / per_lon, 7)}


def geo_to_offset(lat0: float, lon0: float, lat: float, lon: float,
                  radius_km: float = EARTH_RADIUS_KM) -> dict:
    """经纬度 → 相对锚点的米制偏移，附带距离与方位（0°=正北，顺时针）。"""
    per_lat, per_lon = m_per_deg(lat0, radius_km)
    dx = (lon - lon0) * per_lon
    dz = (lat - lat0) * per_lat
    dist = math.hypot(dx, dz)
    bearing = (math.degrees(math.atan2(dx, dz)) + 360.0) % 360.0
    return {"dx_m": round(dx, 2), "dz_m": round(dz, 2),
            "dist_m": round(dist, 2), "bearing_deg": round(bearing, 1)}


def fmt_geo(lat: float, lon: float) -> str:
    return (f"{abs(lat):.4f}°{'N' if lat >= 0 else 'S'} "
            f"{abs(lon):.4f}°{'E' if lon >= 0 else 'W'}")


def fmt_bearing(bearing_deg: float) -> str:
    """方位角 → 中文方位短语（正北/东北偏东…），用于面包屑里人读。"""
    dirs = ["正北", "东北", "正东", "东南", "正南", "西南", "正西", "西北"]
    idx = int((bearing_deg % 360) / 45.0 + 0.5) % 8
    return dirs[idx]


def world_anchor(manifest: dict | None, radius_km: float | None = None) -> dict | None:
    """从世界 manifest 里取地理锚点：manifest.planet.lat/lon 优先，地球量级默认惠州。"""
    planet = (manifest or {}).get("planet") or {}
    rk = planet.get("radius_km", radius_km if radius_km is not None else EARTH_RADIUS_KM)
    lat, lon = planet.get("lat"), planet.get("lon")
    if lat is not None and lon is not None:
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            lat = lon = None
        if lat is not None and lon is not None and abs(lat) <= 89.9 and abs(lon) <= 180:
            return {"name": planet.get("anchor_name") or "自定义锚点", "lat": lat, "lon": lon,
                    "radius_km": float(rk or EARTH_RADIUS_KM)}
    try:
        rk = float(rk or EARTH_RADIUS_KM)
    except (TypeError, ValueError):
        rk = EARTH_RADIUS_KM
    if rk < EARTH_SCALE_KM:
        return None
    return {**DEFAULT_ANCHOR, "radius_km": rk}
