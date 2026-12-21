"""R42：垂直动线（南门入口 / 电梯厅）、entry 起点导航、世界锚点写入、副驾进楼。

这一轮的核心是「宏观进楼之后真的能走」：入口落点在南门内侧、多层楼有电梯厅、
A* 从门口出发而不是从平面图随便一个房间出发。
"""
import json
import uuid

from app import ai_copilot, geo, indoor


def _plan(w=24, d=18, floors=4, seed=7):
    return indoor.build_plan(w, d, floors, seed=seed)


# ---------------- 入口 / 电梯厅 ----------------

def test_plan_has_entry_and_lift_when_multifloor():
    p = _plan()
    e = p["entry"]
    assert e["floor"] == 1 and e["facing"] == "南"
    # 入口必须贴南墙：z 落在第 1 层网格最后一两行里
    assert e["z"] > p["depth_m"] * 0.75
    assert 0 < e["inside"]["x"] < p["width_m"]
    # 门洞在外墙之外
    assert e["outside"]["z"] > p["depth_m"]
    assert p["lift"]["floors"] == [1, 2, 3, 4]
    assert p["lift"]["label"] == "电梯厅"


def test_single_floor_has_no_lift():
    p = _plan(floors=1)
    assert p["lift"] is None
    assert p["entry"]["floor"] == 1


def test_entry_is_deterministic_and_in_digest():
    a, b = _plan(seed=11), _plan(seed=11)
    assert a["entry"] == b["entry"] and a["lift"] == b["lift"]
    assert a["plan_digest"] == b["plan_digest"]
    c = _plan(seed=12)
    assert c["plan_digest"] != a["plan_digest"]


def test_route_from_entry_can_reach_upper_floor():
    p = _plan()
    target = p["floors_data"][2]["rooms"][0]["center"]
    r = indoor.route(p, {"entry": True}, {"x": target[0], "z": target[1], "floor": 3})
    assert r["ok"], r
    assert r["floors"][0] == 1 and r["floors"][-1] == 3
    # 起点就在门口，不该跑到别的房间再出发
    sx, sz = r["waypoints"][0]["x"], r["waypoints"][0]["z"]
    assert abs(sx - p["entry"]["inside"]["x"]) < indoor.CELL * 1.5
    assert abs(sz - p["entry"]["inside"]["z"]) < indoor.CELL * 1.5


# ---------------- 世界锚点写入 ----------------

def _user(client):
    u = f"r42_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tid = r.json()["tenant_id"]
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}


def _world(client, headers):
    wid = f"w_r42_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/worlds", json={"world_id": wid, "name": "锚点世界",
                                         "visibility": "private"}, headers=headers)
    assert r.status_code == 200, r.text
    return wid


def _manifest(wid):
    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT manifest_json FROM worlds WHERE world_id=?", (wid,)).fetchone()
    return json.loads(row["manifest_json"] or "{}")


def test_set_planet_writes_anchor(client):
    h = _user(client)
    wid = _world(client, h)
    r = client.post(f"/api/worlds/{wid}/planet",
                    json={"radius_km": 5000, "lat": 23.1115, "lon": 114.4152,
                          "anchor_name": "惠州"}, headers=h)
    assert r.status_code == 200, r.text
    planet = _manifest(wid)["planet"]
    assert planet["lat"] == 23.1115 and planet["lon"] == 114.4152
    assert planet["anchor_name"] == "惠州"
    assert geo.world_anchor(_manifest(wid))["name"] == "惠州"


def test_set_planet_rejects_half_anchor_and_bad_range(client):
    h = _user(client)
    wid = _world(client, h)
    r = client.post(f"/api/worlds/{wid}/planet", json={"radius_km": 5000, "lat": 23.1}, headers=h)
    assert r.status_code == 400 and "lat_lon_both_required" in r.text
    r = client.post(f"/api/worlds/{wid}/planet", json={"radius_km": 5000, "lat": 91, "lon": 0}, headers=h)
    assert r.status_code == 400 and "bad_latlon" in r.text
    r = client.post(f"/api/worlds/{wid}/planet",
                    json={"radius_km": 5000, "lat": "abc", "lon": "def"}, headers=h)
    assert r.status_code == 400 and "bad_latlon" in r.text


# ---------------- 进楼：API 与副驾共用 ----------------

def test_from_world_returns_entry_lift_and_geo(client):
    wid = f"w_r42_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/indoor/from_world", json={
        "world_id": wid, "building_key": "main:3", "label": "测试楼",
        "kind": "tower", "x_m": 120.0, "z_m": -40.0})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["plan"]["entry"]["facing"] == "南"
    assert "°" in d["geo"]["text"]
    # 同一栋楼再进：同 id（复用），经纬一致
    r2 = client.post("/api/indoor/from_world", json={
        "world_id": wid, "building_key": "main:3", "label": "测试楼",
        "kind": "tower", "x_m": 120.0, "z_m": -40.0})
    assert r2.json()["id"] == d["id"]
    assert r2.json()["geo"]["text"] == d["geo"]["text"]


def test_from_world_bad_offset_is_400(client):
    r = client.post("/api/indoor/from_world", json={
        "world_id": "w_x", "building_key": "b1", "x_m": "left"})
    assert r.status_code == 400 and "bad_offset" in r.text


def test_copilot_bldg_enter_creates_scene_and_links():
    calls = ai_copilot.plan("进 17 号楼")
    assert calls and calls[0]["tool"] == "bldg.enter"
    assert calls[0]["args"]["building"] == "main:17"
    out = ai_copilot.SKILLS["bldg.enter"]["run"]({"building": "main:17", "world_id": "w_r42_copilot"})
    assert out["card"]["type"] == "kv"
    assert "indoor.html" in out["text"] and "world=w_r42_copilot" in out["text"]
    flat = {i["k"]: i["v"] for i in out["card"]["items"]}
    assert flat["世界"] == "w_r42_copilot"
    assert "南门" in flat["入口"]


def test_copilot_bldg_enter_without_building_explains():
    out = ai_copilot.SKILLS["bldg.enter"]["run"]({})
    assert out["card"] is None and "哪一栋" in out["text"]


def test_copilot_enter_does_not_hijack_search():
    calls = ai_copilot.plan("搜一下楼梯相关的文件")
    assert calls[0]["tool"] == "files.search"


def test_room_route_prefers_entry():
    # 副驾室内导航应从入口出发；拿最新场景跑一遍，至少不能 500
    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT plan_json FROM indoor_scenes ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return
    plan = json.loads(row["plan_json"])
    if "entry" not in plan:
        return
    rooms = plan["floors_data"][-1]["rooms"]
    out = ai_copilot.SKILLS["room.route"]["run"]({"room": rooms[0]["name"], "floor": plan["floors"]})
    assert out["card"] is not None
