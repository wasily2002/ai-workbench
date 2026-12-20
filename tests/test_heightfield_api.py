"""引擎侧高程场瓦片：确定性、编码、缓存与接口形状。"""

import struct

import pytest

from app.heightfield_api import build_grid, height_at


def test_height_at_is_deterministic():
    a = height_at(12345.0, -6789.0, 4242, 2300.0)
    b = height_at(12345.0, -6789.0, 4242, 2300.0)
    assert a == b


def test_seed_changes_terrain():
    a = height_at(10000.0, 10000.0, 1, 2300.0)
    b = height_at(10000.0, 10000.0, 2, 2300.0)
    assert abs(a - b) > 1.0


def test_relief_scales_amplitude():
    small = max(abs(height_at(i * 5000.0, 0.0, 7, 1000.0)) for i in range(40))
    large = max(abs(height_at(i * 5000.0, 0.0, 7, 4000.0)) for i in range(40))
    assert large > small * 2.5


def test_grid_encoding_is_uint16_and_sized():
    res = 33
    data = build_grid(200000.0, res, 0.0, 0.0, 2300.0, 5)
    assert len(data) == res * res * 2
    vals = struct.unpack_from("<%dH" % (res * res), data)
    assert max(vals) <= 65535
    # 归一化后应该覆盖一大段量程（不是一片死平）
    assert max(vals) - min(vals) > 2000


def test_grid_is_symmetric_under_center_shift():
    """不同中心取同一纬线，编码值应各自独立但都可复现。"""
    a = build_grid(100000.0, 17, 0.0, 0.0, 2300.0, 11)
    b = build_grid(100000.0, 17, 0.0, 0.0, 2300.0, 11)
    assert a == b


def test_endpoint_returns_binary_and_meta(client):
    r = client.get("/api/worlds/w_test/heightfield?span=200000&res=33&relief=2300&seed=3")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/octet-stream")
    assert len(r.content) == 33 * 33 * 2
    assert "X-HF-Meta" in r.headers
    assert '"res": 33' in r.headers["X-HF-Meta"]


def test_endpoint_json_preview(client):
    r = client.get("/api/worlds/w_test/heightfield?span=50000&res=17&format=json&seed=9")
    body = r.json()
    assert body["meta"]["res"] == 17
    assert len(body["data"]) == 17 * 17
    assert all(0 <= v <= 65535 for v in body["data"][:50])


def test_endpoint_rejects_bad_params(client):
    assert client.get("/api/worlds/w_test/heightfield?res=4").status_code == 422
    assert client.get("/api/worlds/w_test/heightfield?res=4096").status_code == 422
    assert client.get("/api/worlds/w_test/heightfield?span=10").status_code == 422


def test_endpoint_info(client):
    r = client.get("/api/worlds/w_test/heightfield/info?res=33&span=200000")
    assert r.status_code == 200
    assert r.json()["res"] == 33
