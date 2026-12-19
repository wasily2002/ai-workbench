"""060 飞船存档 + 多人转发字段校验。"""
import uuid


def _new_user(client):
    u = f"ship_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _lib_world(client, headers, tenant_id):
    return f"w_lib_{tenant_id}"


def test_ship_state_roundtrip(client):
    tenant_id, headers = _new_user(client)
    wid = _lib_world(client, headers, tenant_id)
    r = client.get(f"/api/worlds/{wid}/ship", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["exists"] is False
    assert r.json()["state"]["energy"] == 100

    state = {"x": 120.5, "y": 0, "z": -88.25, "vx": 3, "vz": -4,
             "heading": 1.25, "energy": 72, "hull": 91,
             "stats": {"kills": 2, "warps": 1},
             "missions": [{"id": "scan", "progress": 3, "done": False}]}
    r = client.put(f"/api/worlds/{wid}/ship", json={"state": state}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["saved"] is True

    got = client.get(f"/api/worlds/{wid}/ship", headers=headers).json()
    assert got["exists"] is True
    assert round(got["state"]["x"], 2) == 120.5
    assert round(got["state"]["z"], 2) == -88.25
    assert got["state"]["energy"] == 72
    assert got["state"]["stats"]["kills"] == 2
    assert got["state"]["missions"][0]["progress"] == 3


def test_ship_state_upsert_and_clamp(client):
    tenant_id, headers = _new_user(client)
    wid = _lib_world(client, headers, tenant_id)
    client.put(f"/api/worlds/{wid}/ship", json={"state": {"x": 1, "energy": 50}}, headers=headers)
    r = client.put(f"/api/worlds/{wid}/ship",
                   json={"state": {"x": 2, "energy": 250, "hull": -10}}, headers=headers)
    assert r.status_code == 200
    got = client.get(f"/api/worlds/{wid}/ship", headers=headers).json()["state"]
    assert round(got["x"], 2) == 2
    assert 0 <= got["energy"] <= 100
    assert 0 <= got["hull"] <= 100


def test_ship_state_isolated_by_world(client):
    tenant_id, headers = _new_user(client)
    a = _lib_world(client, headers, tenant_id)
    b = f"w_pub_{uuid.uuid4().hex[:6]}"
    client.post("/api/worlds", json={"name": "飞船隔离", "visibility": "public", "world_id": b},
                headers=headers)
    client.put(f"/api/worlds/{a}/ship", json={"state": {"x": 11}}, headers=headers)
    got_b = client.get(f"/api/worlds/{b}/ship", headers=headers).json()
    assert got_b["exists"] is False or got_b["state"]["x"] != 11
