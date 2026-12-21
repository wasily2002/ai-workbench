"""R25：室内（中观）—— 平面图可复现、墙与门可走、A* 真能穿门穿层。"""

import math

from app import indoor
from app.db import get_conn

PLAN = indoor.build_plan(width_m=30, depth_m=20, floors=2, seed=777)


def test_plan_is_deterministic():
    again = indoor.build_plan(width_m=30, depth_m=20, floors=2, seed=777)
    assert again["plan_digest"] == PLAN["plan_digest"]
    other = indoor.build_plan(width_m=30, depth_m=20, floors=2, seed=778)
    assert other["plan_digest"] != PLAN["plan_digest"]
    assert indoor.digest(PLAN) == PLAN["plan_digest"]


def test_rooms_cover_the_footprint_without_overlap():
    for fd in PLAN["floors_data"]:
        area = sum(r["area"] for r in fd["rooms"])
        assert abs(area - PLAN["width_m"] * PLAN["depth_m"]) < 1.0
        for r in fd["rooms"]:
            assert r["w"] >= 1.0 and r["h"] >= 1.0


def test_walkable_grid_and_ascii():
    txt = indoor.ascii_map(PLAN, 1)
    rows = txt.splitlines()
    assert len(rows) == PLAN["grid"][1] and len(rows[0]) == PLAN["grid"][0]
    assert "#" in txt and "." in txt
    grid = indoor.Grid(PLAN)
    # 墙角一定是墙，房间中心一定可走
    assert not grid.walkable(1, 0, 0)
    for room in PLAN["floors_data"][0]["rooms"]:
        cx, cz = grid.cell_of(*room["center"])
        assert grid.walkable(1, cx, cz), room["label"]


def test_route_between_two_rooms_stays_on_walkable_cells():
    grid = indoor.Grid(PLAN)
    rooms = PLAN["floors_data"][0]["rooms"]
    a, b = rooms[0], rooms[-1]
    r = indoor.route(PLAN, {"x": a["center"][0], "z": a["center"][1]},
                     {"x": b["center"][0], "z": b["center"][1]})
    assert r["ok"] is True
    assert len(r["waypoints"]) >= 2
    assert r["length_m"] > 3.0
    assert math.isfinite(r["length_m"])
    # 每个路径点都落在可走格上（不是穿墙飞行）
    for p in r["waypoints"]:
        cx, cz = grid.cell_of(p["x"], p["z"])
        assert grid.walkable(p["floor"], cx, cz), p


def test_route_crosses_floors_through_stairs():
    rooms1 = PLAN["floors_data"][0]["rooms"]
    rooms2 = PLAN["floors_data"][1]["rooms"]
    far2 = max(rooms2, key=lambda r: abs(r["center"][0] - rooms1[0]["center"][0]))
    r = indoor.route(PLAN, {"x": rooms1[0]["center"][0], "z": rooms1[0]["center"][1], "floor": 1},
                     {"x": far2["center"][0], "z": far2["center"][1], "floor": 2})
    assert r["ok"] is True
    assert r["floors"] == [1, 2], "跨层路径必须真的经过两层"
    assert r["length_m"] > 4.0


def test_point_on_wall_is_snapped_not_failed():
    grid = indoor.Grid(PLAN)
    r = indoor.route(PLAN, {"x": 0.0, "z": 0.0}, {"x": 15.0, "z": 10.0})
    assert r["ok"] is True
    first = r["waypoints"][0]
    cx, cz = grid.cell_of(first["x"], first["z"])
    assert grid.walkable(1, cx, cz)


def test_api_create_scene_is_idempotent_and_route_by_room_name(client):
    a = client.post("/api/indoor/scenes", json={"name": "验收楼", "width_m": 28, "depth_m": 18,
                                                "floors": 2, "seed": 4242}).json()
    b = client.post("/api/indoor/scenes", json={"width_m": 28, "depth_m": 18,
                                                "floors": 2, "seed": 4242}).json()
    assert a["id"] == b["id"], "同一份平面图不该建两条记录"
    assert a["summary"]["rooms"] >= 4

    plan = a["plan"]
    start = plan["floors_data"][0]["rooms"][0]["center"]
    r = client.post(f"/api/indoor/scenes/{a['id']}/route",
                    json={"from": {"x": start[0], "z": start[1]}, "to": {"room": "主厅"}}).json()
    assert r["ok"] is True and r["length_m"] >= 0 and r["waypoints"]
    m = client.get(f"/api/indoor/scenes/{a['id']}/map?floor=1").json()
    assert m["ascii"].count("\n") + 1 == plan["grid"][1]


def test_copilot_has_indoor_skills(client):
    from app import ai_copilot
    names = {s["name"] for s in ai_copilot.skills_catalog()}
    assert {"room.list", "room.route"} <= names
    assert [c["tool"] for c in ai_copilot.plan("带我去主厅")] == ["room.route"]
    assert ai_copilot.plan("有哪些房间")[0]["tool"] == "room.list"
