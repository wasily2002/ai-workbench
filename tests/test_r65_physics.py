"""R65 物理内核：单位、确定性、行星差异。

这些断言不是在测"数值好不好看"，而是在测**可对外承诺的性质**：
同一初始态同一 tick → 同一 hash；地球比火星落得快；没有空气就没有风。
"""

from __future__ import annotations

import pytest

from app import physics


def _person(y: float = 100.0, kind: str = "person") -> list[dict]:
    return [physics.make_body({"id": "p", "kind": kind, "pos": [0.0, y, 0.0],
                               "size": [0.5, 1.7, 0.3], "mass": 70.0}, 0)]


def test_same_input_same_hash():
    env = physics.env_for("earth")
    a = physics.simulate(_person(), env, 60)
    b = physics.simulate(_person(), env, 60)
    assert a["state_hash"] == b["state_hash"]
    assert a["bodies"] == b["bodies"]


def test_different_ticks_different_hash():
    env = physics.env_for("earth")
    assert physics.simulate(_person(), env, 30)["state_hash"] != \
        physics.simulate(_person(), env, 60)["state_hash"]


def test_earth_falls_faster_than_mars():
    earth = physics.simulate(_person(), physics.env_for("earth"), 60)
    mars = physics.simulate(_person(), physics.env_for("mars"), 60)
    assert earth["bodies"][0]["pos"][1] < mars["bodies"][0]["pos"][1]


def test_moon_has_no_air_so_no_wind_drift():
    wind = {"wind": [10.0, 0.0, 0.0]}
    moon = physics.simulate(_person(), physics.env_for("moon", wind), 120)
    earth = physics.simulate(_person(), physics.env_for("earth", wind), 120)
    assert moon["bodies"][0]["pos"][0] == 0.0
    assert earth["bodies"][0]["pos"][0] > 0.5


def test_ground_contact_stops_the_body():
    b = physics.make_body({"id": "box", "pos": [0, 0.5, 0], "size": [1, 1, 1], "mass": 10}, 0)
    r = physics.simulate([b], physics.env_for("earth"), 240)
    assert r["lowest_m"] == pytest.approx(0.0, abs=1e-6)
    assert abs(r["bodies"][0]["vel"][1]) < 1e-6


def test_bodies_do_not_interpenetrate():
    a = physics.make_body({"id": "a", "pos": [0, 0.5, 0], "size": [1, 1, 1], "mass": 1}, 0)
    b = physics.make_body({"id": "b", "pos": [0.2, 0.5, 0], "size": [1, 1, 1], "mass": 1}, 1)
    r = physics.simulate([a, b], physics.env_for("earth"), 30)
    ax, bx = r["bodies"][0]["pos"][0], r["bodies"][1]["pos"][0]
    assert abs(ax - bx) >= 1.0 - 1e-3


def test_blackhole_is_flagged_and_bad_gravity_rejected():
    assert physics.planet("blackhole")["extreme"] is True
    with pytest.raises(ValueError):
        physics.env_for("earth", {"g": 500.0})        # 地球上 500 m/s² 是数据错误
    with pytest.raises(ValueError):
        physics.env_for("earth", {"g": 0.0})
    with pytest.raises(ValueError):
        physics.env_for("mars", {"rain_mm_h": -1})
    with pytest.raises(ValueError):
        physics.planet("nibiru")


def test_units_are_meters_not_pixels():
    """1.7 m 的人站在地面上，底面必须正好在 y=0，而不是"像素对齐"。"""
    b = physics.make_body({"id": "p", "pos": [0, 50, 0], "size": [0.5, 1.7, 0.3], "mass": 70}, 0)
    r = physics.simulate([b], physics.env_for("earth"), 600)
    assert r["bodies"][0]["pos"][1] == pytest.approx(0.85, abs=1e-3)


def test_invalid_dt_and_ticks_rejected():
    env = physics.env_for("earth")
    with pytest.raises(ValueError):
        physics.simulate(_person(), env, 1, dt=0)
    with pytest.raises(ValueError):
        physics.simulate(_person(), env, 1, dt=5)
    with pytest.raises(ValueError):
        physics.simulate(_person(), env, -1)


# ---------- API 层（R65 自检补的两条回归） ----------

def _client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


def _replay_body(ticks):
    return {"planet": "earth", "dt": 1 / 60, "ticks": ticks,
            "bodies": [{"id": "p", "kind": "person", "pos": [0, 20, 0],
                        "size": [0.5, 1.7, 0.3], "mass": 70}]}


def test_http_replay_honours_ticks_and_rejects_zero():
    """/replay 必须真的按请求的帧数跑。

    回归的背景是真事故：`int(body.ticks or 60)` 把"显式传 0"静默变成 60 帧，
    前端传什么都会拿到 60 帧的结果，hash 对不上却查不出原因。
    """
    c = _client()
    r30 = c.post("/api/physics/replay", json=_replay_body(30))
    assert r30.status_code == 200, r30.text
    assert r30.json()["ticks"] == 30

    r60 = c.post("/api/physics/replay", json=_replay_body(60))
    assert r60.json()["ticks"] == 60
    assert r60.json()["state_hash"] != r30.json()["state_hash"]

    assert c.post("/api/physics/replay", json=_replay_body(0)).status_code == 400
    assert c.post("/api/physics/replay", json=_replay_body(4000)).status_code == 400


def test_http_replay_is_reproducible():
    c = _client()
    a = c.post("/api/physics/replay", json=_replay_body(45)).json()
    b = c.post("/api/physics/replay", json=_replay_body(45)).json()
    assert a["state_hash"] == b["state_hash"]

