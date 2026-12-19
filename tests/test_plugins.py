"""L3 插件系统（v5.0 P1）：manifest / 安装 / 授权 / 启用 / world tick 写事件 / 审计。"""
import uuid


def _new_user(client):
    u = f"plg_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def test_manifest_validation_v5():
    from app.plugins import validate_manifest
    assert "bad_type" in validate_manifest({"plugin_id": "x1", "version": "1.0.0", "type": "weird",
                                            "name": "x", "entry": "p.py"})
    assert "bad_permissions" in validate_manifest({"plugin_id": "x1", "version": "1.0.0",
                                                   "type": "view", "name": "x", "entry": "p.py",
                                                   "client_entry": "c.js",
                                                   "permissions": ["root:all"]})
    assert "client_entry_required" in validate_manifest(
        {"plugin_id": "x1", "version": "1.0.0", "type": "view", "name": "x", "entry": "p.py"})
    assert validate_manifest({"plugin_id": "sim.demo", "version": "1.0.0", "type": "sim",
                              "name": "d", "entry": "p.py", "api": {"tick": "on_tick"}}) == []


def test_sim_clock_full_loop(client):
    tenant_id, h = _new_user(client)
    world_id = client.get("/api/library/default", headers=h).json()["world_id"]

    r = client.post("/api/plugins/install", json={"plugin_id": "sim.clock"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["plugin_id"] == "sim.clock"

    r = client.post("/api/plugins/sim.clock/enable",
                    json={"world_id": world_id, "config": {"tick_seconds": 5}}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True

    r = client.post(f"/api/worlds/{world_id}/tick", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["fired"][0]["plugin_id"] == "sim.clock"

    evs = client.get(f"/api/worlds/{world_id}/events", headers=h).json()
    assert [e for e in evs if e["event_type"] == "clock_tick"], evs

    from app.db import get_conn
    with get_conn() as conn:
        st = conn.execute("SELECT tick_count FROM world_tick_state WHERE world_id=?",
                          (world_id,)).fetchone()
    assert st and st["tick_count"] >= 1

    clock = client.get(f"/api/plugins/clock?world_id={world_id}", headers=h).json()
    assert clock["clock"]["tick"] >= 1

    evs = client.get("/api/plugins/events?plugin_id=sim.clock", headers=h).json()["events"]
    kinds = {e["event_type"] for e in evs}
    assert {"install", "enable", "tick"} <= kinds


def test_view_plugin_lifecycle(client):
    tenant_id, h = _new_user(client)
    r = client.post("/api/plugins/install", json={"plugin_id": "view.fps"}, headers=h)
    assert r.status_code == 200 and r.json()["plugin_id"] == "view.fps"

    # ui:mount 不属于默认权限，需显式授予（v5.0 权限矩阵）
    r = client.post("/api/plugins/permissions/grant",
                    json={"plugin_id": "view.fps", "permissions": ["ui:mount"]}, headers=h)
    assert r.status_code == 200, r.text
    r = client.post("/api/plugins/view.fps/enable", json={}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is True

    items = client.get("/api/plugins", headers=h).json()["items"]
    fps = [p for p in items if p["plugin_id"] == "view.fps"][0]
    assert fps["type"] == "view" and fps["enabled"] is True

    assert client.post("/api/plugins/view.fps/disable", headers=h).json()["enabled"] is False
    assert client.delete("/api/plugins/view.fps", headers=h).json()["ok"] is True
    assert client.get("/api/plugins", headers=h).json()["items"] == []


def test_legacy_alias_still_works(client):
    tenant_id, h = _new_user(client)
    r = client.post("/api/plugins/install", json={"plugin_id": "sim_clock"}, headers=h)
    assert r.status_code == 200
    assert r.json()["plugin_id"] == "sim.clock"


def test_dangerous_permission_requires_grant(client):
    tenant_id, h = _new_user(client)
    manifest = {
        "plugin_id": "tool.netprobe",
        "version": "0.1.0",
        "type": "tool",
        "name": "外网探测（测试）",
        "entry": "plugin.py",
        "permissions": ["read:world", "emit:events", "net:outbound"],
    }
    r = client.post("/api/plugins/install",
                    json={"plugin_id": "tool.netprobe", "manifest": manifest}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["missing_permissions"] == ["net:outbound"]

    r = client.post("/api/plugins/tool.netprobe/enable", json={}, headers=h)
    assert r.status_code == 403
    assert r.json()["detail"]["missing"] == ["net:outbound"]

    r = client.post("/api/plugins/permissions/grant",
                    json={"plugin_id": "tool.netprobe", "permissions": ["net:outbound"]},
                    headers=h)
    assert r.status_code == 200, r.text
    assert "net:outbound" in r.json()["granted"]

    r = client.post("/api/plugins/tool.netprobe/enable", json={}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is True

    perms = client.get("/api/plugins/permissions/tool.netprobe", headers=h).json()
    assert perms["missing"] == []

    evs = client.get("/api/plugins/events?plugin_id=tool.netprobe", headers=h).json()["events"]
    kinds = [e["event_type"] for e in evs]
    assert "enable_denied" in kinds and "permissions_granted" in kinds


def test_enable_rejects_foreign_world(client):
    tenant_id, h = _new_user(client)
    client.post("/api/plugins/install", json={"plugin_id": "sim.clock"}, headers=h)
    r = client.post("/api/plugins/sim.clock/enable",
                    json={"world_id": "w_lib_not_mine"}, headers=h)
    assert r.status_code == 400


def test_tick_throttled_by_world_tick_state(client):
    tenant_id, h = _new_user(client)
    world_id = client.get("/api/library/default", headers=h).json()["world_id"]
    client.post("/api/plugins/install", json={"plugin_id": "sim.clock"}, headers=h)
    client.post("/api/plugins/sim.clock/enable",
                json={"world_id": world_id, "config": {"tick_seconds": 3600}}, headers=h)
    from app.plugins import tick_world
    assert tick_world(world_id, force=True)["fired"]
    assert tick_world(world_id, force=False)["fired"] == []
