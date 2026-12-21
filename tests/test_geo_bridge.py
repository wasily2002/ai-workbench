"""R41：宏观（星图）→ 中观（室内）打通。

要点：
  1. 米制偏移 ↔ 经纬 必须可逆（否则「同一栋楼」在星图和中观里不是一个点）；
  2. 同一 (世界, 楼) 永远得到同一份平面（刷新/换设备进同一栋楼不能变户型）；
  3. 进楼后场景带着经纬与来源楼落库，能被反查（nearest）与回跳（面包屑用）。
"""

from __future__ import annotations

import json

from app import geo, indoor


def test_offset_geo_roundtrip():
    a = geo.DEFAULT_ANCHOR
    p = geo.offset_to_geo(a["lat"], a["lon"], 78.0, 45.0)
    back = geo.geo_to_offset(a["lat"], a["lon"], p["lat"], p["lon"])
    assert abs(back["dx_m"] - 78.0) < 0.5
    assert abs(back["dz_m"] - 45.0) < 0.5
    assert abs(back["dist_m"] - (78 ** 2 + 45 ** 2) ** 0.5) < 0.5
    # 东偏北 → 方位 0–90 之间，中文写「东北」
    assert 0 < back["bearing_deg"] < 90
    assert geo.fmt_bearing(back["bearing_deg"]) == "东北"


def test_geo_fmt_and_world_anchor():
    assert geo.fmt_geo(23.1115, 114.4152) == "23.1115°N 114.4152°E"
    # 地球量级：不写锚点也给默认锚（惠州），否则「点楼进楼」没有经纬
    a = geo.world_anchor({}, 6371)
    assert a and a["lat"] == geo.DEFAULT_ANCHOR["lat"]
    # 小行星：不假装在地球上
    assert geo.world_anchor({}, 2100) is None
    # manifest 里写了就用 manifest
    a2 = geo.world_anchor({"planet": {"radius_km": 6371, "lat": 22.5431, "lon": 114.0579}}, 6371)
    assert a2 and a2["lat"] == 22.5431


def test_plan_for_building_deterministic():
    p1, m1 = indoor.plan_for_building("w1", "main:17", "城市楼 17", "tower")
    p2, _ = indoor.plan_for_building("w1", "main:17", "城市楼 17", "tower")
    p3, _ = indoor.plan_for_building("w1", "main:18", "城市楼 18", "tower")
    p4, _ = indoor.plan_for_building("w2", "main:17", "城市楼 17", "tower")
    assert p1["plan_digest"] == p2["plan_digest"]
    assert p1["plan_digest"] != p3["plan_digest"]      # 换楼必须换户型
    assert p1["plan_digest"] != p4["plan_digest"]      # 换世界也必须换
    assert (p1["width_m"], p1["depth_m"], p1["floors"]) == (24.0, 18.0, 4)
    assert m1["kind"] == "tower"


def test_footprint_by_kind():
    dc, _ = indoor.plan_for_building("w1", "main:3", "数据中心 3", "datacenter")
    core, _ = indoor.plan_for_building("w1", "main:4", "核心楼 4", "core")
    assert (dc["width_m"], dc["depth_m"]) == (60.0, 40.0)
    assert (core["width_m"], core["depth_m"]) == (48.0, 32.0)
    # 未知楼种兜底成塔，不能 500
    other, _ = indoor.plan_for_building("w1", "main:5", "怪楼", "spaceship")
    assert other["width_m"] == 24.0


def test_from_world_endpoint(client):
    body = {"world_id": "w_r41", "building_key": "main:17", "label": "城市楼 17",
            "kind": "tower", "x_m": 78.0, "z_m": 45.0}
    r = client.post("/api/indoor/from_world", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["anchor"] and d["anchor"]["lat"] and d["anchor"]["lon"]
    assert d["building"]["key"] == "main:17"
    assert d["geo"]["dist_m"] > 0 and d["geo"]["bearing_text"]
    # 同一栋楼再进一次：同一个场景、同一份平面
    d2 = client.post("/api/indoor/from_world", json=body).json()
    assert d2["id"] == d["id"]
    assert d2["plan"]["plan_digest"] == d["plan"]["plan_digest"]
    # 换楼：新场景
    d3 = client.post("/api/indoor/from_world", json={**body, "building_key": "main:18",
                                                    "label": "城市楼 18"}).json()
    assert d3["id"] != d["id"]
    # 单场景查询也带锚点（面包屑刷新后不能丢）
    one = client.get(f"/api/indoor/scenes/{d['id']}").json()
    assert one["anchor"]["lat"] == d["anchor"]["lat"]
    assert one["building"]["label"] == "城市楼 17"


def test_from_world_latlon_matches_offset(client):
    body = {"world_id": "w_r41b", "building_key": "main:2", "label": "数据中心 2",
            "kind": "datacenter", "x_m": -120.0, "z_m": 260.0}
    d = client.post("/api/indoor/from_world", json=body).json()
    a = geo.DEFAULT_ANCHOR
    expect = geo.offset_to_geo(a["lat"], a["lon"], -120.0, 260.0)
    assert abs(d["anchor"]["lat"] - expect["lat"]) < 1e-6
    assert abs(d["anchor"]["lon"] - expect["lon"]) < 1e-6


def test_from_world_rejects_bad_offset(client):
    r = client.post("/api/indoor/from_world", json={"building_key": "b1", "x_m": "far"})
    assert r.status_code == 400


def test_nearest_finds_new_building(client):
    body = {"world_id": "w_r41c", "building_key": "main:9", "label": "城市楼 9",
            "kind": "tower", "x_m": 10.0, "z_m": 10.0}
    d = client.post("/api/indoor/from_world", json=body).json()
    a = d["anchor"]
    r = client.get(f"/api/indoor/nearest?lat={a['lat']}&lon={a['lon']}&limit=3")
    assert r.status_code == 200
    got = r.json()["scenes"]
    assert got and got[0]["id"] == d["id"] and got[0]["dist_m"] < 1.0
    assert client.get("/api/indoor/nearest?lat=999&lon=0").status_code in (400, 422)


def test_manual_scene_has_no_anchor(client):
    r = client.post("/api/indoor/scenes", json={"width_m": 20, "depth_m": 16, "floors": 1,
                                               "seed": 7}).json()
    assert r["anchor"] is None
    assert r["building"] is None
