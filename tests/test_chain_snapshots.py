"""链上快照：可校验、可重放、离线可读、发布幂等。"""
import uuid

from app.chain_snapshots_api import derive_descriptor


def _new_user(client):
    u = f"chain_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _world(client, headers=None, visibility="private"):
    wid = f"w_chain_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/worlds", json={"world_id": wid, "name": "链上测试", "visibility": visibility},
                    headers=headers or {})
    assert r.status_code == 200, r.text
    return wid


def test_publish_then_read_back(client):
    _, h = _new_user(client)
    wid = _world(client, h)

    r = client.post(f"/api/worlds/{wid}/chain_snapshot", headers=h)
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["world_id"] == wid
    assert rec["block"] == derive_descriptor(wid)["block"]
    assert len(rec["sha256"]) == 64
    assert rec["spec"]["world_id"] == wid and rec["spec"]["size"] == 256
    assert rec["spec"]["projection"] == "ortho-equirect"
    assert rec["snapshot_at"].count("-") == 2 and ":" in rec["snapshot_at"]

    one = client.get(f"/api/worlds/{wid}/chain_snapshot")
    assert one.status_code == 200 and one.json()["sha256"] == rec["sha256"]

    listed = client.get("/api/chain_snapshots", params={"limit": 500}).json()
    assert listed["total"] >= 1
    assert any(it["world_id"] == wid for it in listed["items"])


def test_publish_is_idempotent_and_deterministic(client):
    _, h = _new_user(client)
    wid = _world(client, h)
    a = client.post(f"/api/worlds/{wid}/chain_snapshot", headers=h).json()
    b = client.post(f"/api/worlds/{wid}/chain_snapshot", headers=h).json()
    assert (a["block"], a["sha256"], a["snapshot_at"]) == (b["block"], b["sha256"], b["snapshot_at"])
    # 描述符是纯函数：换进程/换机器复算结果一致
    again = derive_descriptor(wid)
    assert again["block"] == a["block"] and again["sha256"] == a["sha256"]


def test_unpublished_world_gives_derived_fallback(client):
    _, h = _new_user(client)
    wid = _world(client, h)
    r = client.get(f"/api/worlds/{wid}/chain_snapshot")
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["derived"]["world_id"] == wid
    assert detail["derived"]["block"] >= 1000000


def test_publish_requires_login(client):
    wid = _world(client)
    r = client.post(f"/api/worlds/{wid}/chain_snapshot")
    assert r.status_code == 401


def test_public_world_spec_matches_frontend_kind_rules(client):
    _, h = _new_user(client)
    wid = _world(client, h, visibility="public")
    rec = client.post(f"/api/worlds/{wid}/chain_snapshot", headers=h).json()
    assert rec["spec"]["kind"] in ("ocean", "earth", "ice")
