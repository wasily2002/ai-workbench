"""驾驶舱值班面板：/api/hud/overview 聚合口径 + 迁移耗时记录。"""
import os
import tempfile
import uuid


def _new_user(client):
    u = f"hud_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return u, tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def test_overview_shape(client):
    _, tenant_id, headers = _new_user(client)
    r = client.get("/api/hud/overview", headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()
    for key in ("node", "totals", "schema", "worlds", "peers", "migrations"):
        assert key in d, key
    assert d["node"]["tenant"] == tenant_id
    assert d["schema"]["max_version"] is not None
    assert isinstance(d["worlds"], list) and isinstance(d["peers"], list)
    assert d["migrations"]["source"] in ("runs", "applied_at")
    assert isinstance(d["node"]["db_bytes"], int) and d["node"]["db_bytes"] > 0


def test_overview_counts_world_bytes(client):
    _, tenant_id, headers = _new_user(client)
    # 默认图书馆：注册即建
    worlds = client.get("/api/worlds", headers=headers).json()
    lib = [w for w in worlds if w["world_id"] == f"w_lib_{tenant_id}"][0]

    p = tempfile.mktemp(suffix=".md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("# 驾驶舱\n值班面板要能看到世界体积。\n" * 20)
    try:
        up = client.post("/api/files/import",
                         json={"path": p, "source_type": "test", "tenant_id": tenant_id},
                         headers=headers)
        assert up.status_code == 200, up.text
        client.post(f"/api/worlds/{lib['world_id']}/library/files",
                    json={"file_id": up.json()["file_id"]}, headers=headers)
    finally:
        try:
            os.remove(p)
        except OSError:
            pass

    d = client.get("/api/hud/overview", headers=headers).json()
    mine = [w for w in d["worlds"] if w["world_id"] == lib["world_id"]][0]
    assert mine["files"] >= 1
    assert mine["bytes"] > 0
    # 按字节倒序
    sizes = [w["bytes"] for w in d["worlds"]]
    assert sizes == sorted(sizes, reverse=True)


def test_migration_runs_recorded(client):
    """conftest 已跑过 apply_migrations，064 起应留下耗时记录。"""
    from app.db import get_conn
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT version, duration_ms, ok FROM migration_runs ORDER BY id").fetchall()
    assert rows, "migration_runs 没有记录"
    assert all(r["duration_ms"] is not None for r in rows)
    assert any(r["ok"] == 1 for r in rows)
