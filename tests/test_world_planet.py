"""星体尺寸：引擎提供者可在 manifest 里声明半径，列表接口回传 radius_km 与算力兜底。"""
import json
import uuid

from app.db import get_conn
from app.worlds_api import DEFAULT_RADIUS_KM, MAX_RADIUS_KM, MIN_RADIUS_KM


def _new_user(client):
    u = f"planet_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _world(client, headers=None, visibility="private", manifest=None):
    wid = f"w_planet_{uuid.uuid4().hex[:8]}"
    body = {"world_id": wid, "name": "星体尺寸", "visibility": visibility}
    if manifest is not None:
        body["manifest"] = manifest
    r = client.post("/api/worlds", json=body, headers=headers or {})
    assert r.status_code == 200, r.text
    return wid


def _listed(client, wid):
    rows = client.get("/api/worlds", params={"limit": 500}).json()
    row = next(x for x in rows if x["world_id"] == wid)
    assert "manifest_json" not in row, "列表不泄露整份 manifest"
    return row


def test_default_radius_follows_visibility(client):
    priv = _world(client, visibility="private")
    pub = _world(client, visibility="public")
    assert _listed(client, priv)["radius_km"] == DEFAULT_RADIUS_KM["private"]
    assert _listed(client, pub)["radius_km"] == DEFAULT_RADIUS_KM["public"]
    assert _listed(client, priv)["radius_source"] == "default"


def test_manifest_radius_wins(client):
    wid = _world(client, manifest={"planet": {"radius_km": 6371, "gravity_ms2": 9.8}})
    row = _listed(client, wid)
    assert row["radius_km"] == 6371.0
    assert row["radius_source"] == "manifest"


def test_owner_can_set_planet_and_list_reflects_it(client):
    _, h = _new_user(client)
    wid = _world(client, h)
    r = client.post(f"/api/worlds/{wid}/planet", json={"radius_km": 9550, "atmosphere": True}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["radius_km"] == 9550.0
    row = _listed(client, wid)
    assert row["radius_km"] == 9550.0 and row["radius_source"] == "manifest"

    with get_conn() as conn:
        db_row = conn.execute("SELECT manifest_json FROM worlds WHERE world_id=?", (wid,)).fetchone()
        manifest = json.loads(db_row["manifest_json"])
    assert manifest["planet"]["radius_km"] == 9550.0
    assert manifest["planet"]["atmosphere"] is True


def test_set_planet_requires_owner(client):
    _, h = _new_user(client)
    wid = _world(client, h)
    assert client.post(f"/api/worlds/{wid}/planet", json={"radius_km": 3000}).status_code == 401
    _, other = _new_user(client)
    r = client.post(f"/api/worlds/{wid}/planet", json={"radius_km": 3000}, headers=other)
    assert r.status_code == 403


def test_set_planet_validates_range_and_value(client):
    _, h = _new_user(client)
    wid = _world(client, h)
    assert client.post(f"/api/worlds/{wid}/planet", json={}, headers=h).status_code == 400
    assert client.post(f"/api/worlds/{wid}/planet", json={"radius_km": "abc"}, headers=h).status_code == 400
    assert client.post(f"/api/worlds/{wid}/planet",
                       json={"radius_km": MIN_RADIUS_KM - 1}, headers=h).status_code == 400
    assert client.post(f"/api/worlds/{wid}/planet",
                       json={"radius_km": MAX_RADIUS_KM + 1}, headers=h).status_code == 400
