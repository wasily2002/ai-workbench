"""L3 插件系统 P1：manifest 校验 / 安装启用 / 权限最小化 / 审计 / sim tick。"""
import uuid


def _new_user(client):
    u = f"plg_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def test_manifest_validation_rejects_bad_type():
    from app.plugins import validate_manifest
    assert "bad_type" in validate_manifest({"plugin_id": "x1", "version": "1.0.0",
                                            "type": "weird", "name": "x"})
    assert "bad_permissions" in validate_manifest({"plugin_id": "x1", "version": "1.0.0",
                                                   "type": "view", "name": "x",
                                                   "permissions": ["root:all"]})


def test_install_and_enable_sim_clock_writes_world_events(client):
    tenant_id, h = _new_user(client)
    lib = client.get("/api/library/default", headers=h).json()
    world_id = lib["world_id"]

    r = client.post("/api/plugins/install", json={"plugin_id": "sim_clock"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    # 默认授予 read:files，不需要额外确认
    r = client.post("/api/plugins/sim_clock/enable", json={"world_id": world_id}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True and body["world_id"] == world_id

    # 服务端 tick：写入 world_events(clock_tick)
    from app.db import get_conn
    from app.plugins import run_due_sims
    with get_conn() as conn:
        assert run_due_sims(conn) >= 1
        ev = conn.execute(
            "SELECT payload_json FROM world_events WHERE world_id=? AND event_type='clock_tick' "
            "ORDER BY id DESC LIMIT 1", (world_id,)).fetchone()
    assert ev is not None and "world_time" in ev["payload_json"]

    clock = client.get(f"/api/plugins/clock?world_id={world_id}", headers=h).json()
    assert clock["clock"]["world_time"].startswith("D")

    # 审计有 tick / enable / install
    evs = client.get("/api/plugins/events?plugin_id=sim_clock", headers=h).json()["events"]
    kinds = {e["event_type"] for e in evs}
    assert {"install", "enable", "tick"} <= kinds


def test_view_plugin_enable_disable_uninstall(client):
    tenant_id, h = _new_user(client)
    client.post("/api/plugins/install", json={"plugin_id": "view_fps"}, headers=h)
    r = client.post("/api/plugins/view_fps/enable", json={}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is True

    lst = client.get("/api/plugins", headers=h).json()["plugins"]
    fps = [p for p in lst if p["plugin_id"] == "view_fps"][0]
    assert fps["enabled"] is True and fps["type"] == "view"

    assert client.post("/api/plugins/view_fps/disable", headers=h).json()["enabled"] is False
    assert client.delete("/api/plugins/view_fps", headers=h).json()["ok"] is True
    assert client.get("/api/plugins", headers=h).json()["plugins"] == []


def test_elevated_permission_requires_grant(client):
    tenant_id, h = _new_user(client)
    manifest = {
        "plugin_id": "local_net_probe",
        "version": "0.1.0",
        "type": "tool",
        "name": "外网探测（测试）",
        "permissions": ["read:files", "net:outbound"],
    }
    r = client.post("/api/plugins/install",
                    json={"plugin_id": "local_net_probe", "manifest": manifest}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["missing_permissions"] == ["net:outbound"]

    r = client.post("/api/plugins/local_net_probe/enable", json={}, headers=h)
    assert r.status_code == 403
    detail = r.json()["detail"]
    assert detail["missing"] == ["net:outbound"]

    # 显式授权后启用成功
    r = client.post("/api/plugins/local_net_probe/enable",
                    json={"grant": ["net:outbound"]}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is True

    perms = client.get("/api/plugins/permissions/local_net_probe", headers=h).json()
    assert perms["missing"] == [] and "net:outbound" in perms["granted"]

    # 审计记录了被拒与授予
    evs = client.get("/api/plugins/events?plugin_id=local_net_probe", headers=h).json()["events"]
    kinds = [e["event_type"] for e in evs]
    assert "enable_denied" in kinds and "permission_grant" in kinds


def test_enable_rejects_foreign_world(client):
    tenant_id, h = _new_user(client)
    client.post("/api/plugins/install", json={"plugin_id": "sim_clock"}, headers=h)
    r = client.post("/api/plugins/sim_clock/enable",
                    json={"world_id": "w_lib_not_mine"}, headers=h)
    assert r.status_code == 400
