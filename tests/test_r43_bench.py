"""R43：中观 → 微观打通。

工位（bench）是三个尺度的接缝：室内某间房里那张桌子。钉了工位，
厘米级抓放才不是「凭空在原点抓一块砖」，而是「这栋楼这间房的这张桌子上抓」。
"""
import json
import uuid

from app import ai_copilot


def _scene(client):
    r = client.post("/api/indoor/scenes", json={"width_m": 24, "depth_m": 18, "floors": 2,
                                                "seed": 20261222})
    assert r.status_code == 200, r.text
    return r.json()


def test_bench_pin_and_reuse(client):
    sc = _scene(client)
    room = sc["plan"]["floors_data"][0]["rooms"][0]["name"]
    r = client.post("/api/micro/benches", json={"scene_id": sc["id"], "room": room})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["room"] == room and b["scene_id"] == sc["id"]
    assert b["hint"]
    # 同一间房再钉一次：同一张工位，不会堆桌子
    r2 = client.post("/api/micro/benches", json={"scene_id": sc["id"], "room": room, "floor": 2})
    assert r2.json()["id"] == b["id"]
    assert r2.json()["floor"] == 2


def test_bench_bad_inputs(client):
    r = client.post("/api/micro/benches", json={"scene_id": "x", "room": "主厅"})
    assert r.status_code == 400 and "bad_scene_id" in r.text
    r = client.post("/api/micro/benches", json={"scene_id": 1, "room": "  "})
    assert r.status_code == 400 and "room_required" in r.text
    r = client.post("/api/micro/benches", json={"scene_id": 999999, "room": "主厅"})
    assert r.status_code == 404 and "scene_not_found" in r.text


def test_bench_detail_carries_scene_chain(client):
    sc = _scene(client)
    room = sc["plan"]["floors_data"][0]["rooms"][1]["name"]
    b = client.post("/api/micro/benches", json={"scene_id": sc["id"], "room": room}).json()
    d = client.get(f"/api/micro/benches/{b['id']}").json()
    assert d["scene"]["id"] == sc["id"]
    assert d["scene"]["name"] == sc["name"]
    assert d["label"]
    r = client.get("/api/micro/benches/999999")
    assert r.status_code == 404 and "bench_not_found" in r.text


def test_bench_list_filters_by_scene(client):
    sc = _scene(client)
    room = sc["plan"]["floors_data"][0]["rooms"][2]["name"]
    client.post("/api/micro/benches", json={"scene_id": sc["id"], "room": room})
    rows = client.get("/api/micro/benches", params={"scene_id": sc["id"]}).json()["benches"]
    assert rows and all(x["scene_id"] == sc["id"] for x in rows)


def test_pick_records_bench_id(client):
    sc = _scene(client)
    room = sc["plan"]["floors_data"][0]["rooms"][0]["name"]
    b = client.post("/api/micro/benches", json={"scene_id": sc["id"], "room": room}).json()
    p = client.post("/api/micro/pick", json={
        "start": [0.35, 0, 0.02], "goal": [0.15, 0.25, 0.02], "bench_id": b["id"]}).json()
    assert p.get("task_id")
    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT bench_id, ok FROM micro_tasks WHERE id=?",
                           (p["task_id"],)).fetchone()
    assert row["bench_id"] == b["id"]
    # 不存在的工位必须 404，不能默默记成 NULL
    r = client.post("/api/micro/pick", json={"start": [0.35, 0, 0.02], "goal": [0.15, 0.25, 0.02],
                                             "bench_id": 999999})
    assert r.status_code == 404 and "bench_not_found" in r.text
    r = client.post("/api/micro/pick", json={"start": [0.35, 0, 0.02], "goal": [0.15, 0.25, 0.02],
                                             "bench_id": "desk"})
    assert r.status_code == 400 and "bad_bench_id" in r.text


def test_copilot_bench_pin_intent_and_run():
    calls = ai_copilot.plan("在房间5钉一张工位")
    assert calls and calls[0]["tool"] == "bench.pin"
    out = ai_copilot.SKILLS["bench.pin"]["run"]({"room": ""})
    # 没给房间时应该反问有哪些房间，而不是瞎钉
    assert out["card"] is None and ("哪一间" in out["text"] or "还没有" in out["text"])
