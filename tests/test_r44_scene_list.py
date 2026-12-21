"""R44：最近进过的楼 —— 距离与「是否还在视野内」。

卫星城走远后星图会卸载这组楼，但室内场景仍然留在库里。
列表如果不说这件事，用户看到一排楼会以为都还在眼前。
"""
import uuid


def _fw(client, x_m, z_m, key=None):
    wid = f"w_r44_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/indoor/from_world", json={
        "world_id": wid, "building_key": key or f"main:{uuid.uuid4().hex[:4]}",
        "label": "R44 楼", "kind": "tower", "x_m": x_m, "z_m": z_m})
    assert r.status_code == 200, r.text
    return r.json()


def test_near_building_is_in_view(client):
    d = _fw(client, 120.0, 0.0)
    rows = client.get("/api/indoor/scenes", params={"limit": 50}).json()
    row = next(x for x in rows["scenes"] if x["id"] == d["id"])
    assert row["dist_m"] is not None and row["dist_m"] <= rows["in_view_m"]
    assert row["in_view"] is True
    assert row["bearing_text"] in ("正东", "正西", "正北", "正南",
                                   "东北", "东南", "西南", "西北")
    assert row["geo_text"].endswith(("E", "W"))


def test_far_building_is_marked_out_of_view(client):
    d = _fw(client, 9000.0, 0.0)
    rows = client.get("/api/indoor/scenes", params={"limit": 50}).json()
    row = next(x for x in rows["scenes"] if x["id"] == d["id"])
    assert row["dist_m"] > rows["in_view_m"]
    assert row["in_view"] is False


def test_manual_scene_has_no_distance(client):
    r = client.post("/api/indoor/scenes", json={"width_m": 20, "depth_m": 14, "floors": 1, "seed": 4401})
    assert r.status_code == 200, r.text
    d = r.json()
    rows = client.get("/api/indoor/scenes", params={"limit": 50}).json()
    row = next(x for x in rows["scenes"] if x["id"] == d["id"])
    assert row["dist_m"] is None and row["in_view"] is None and row["geo_text"] is None
