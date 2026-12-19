"""v4.0 世界图书馆引擎：默认图书馆 / 自动收录 / 世界内检索问答 / 移出 / Fork 复制引用。"""
import os
import tempfile
import uuid


def _new_user(client):
    u = f"lib_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return u, tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _import_md(client, headers, tenant_id, text="# 图书馆用例\n紫色彗星在世界图书馆里。\n"):
    p = tempfile.mktemp(suffix=".md")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        r = client.post("/api/files/import",
                        json={"path": p, "source_type": "test", "tenant_id": tenant_id},
                        headers=headers)
        return r.json()
    finally:
        try:
            os.remove(p)
        except OSError:
            pass


def test_register_creates_single_default_library(client):
    _, tenant_id, headers = _new_user(client)
    worlds = client.get("/api/worlds", headers=headers).json()
    libs = [w for w in worlds if w.get("is_default_library") and w.get("tenant_id") == tenant_id]
    assert len(libs) == 1, worlds
    assert libs[0]["kind"] == "library"
    assert libs[0]["world_id"] == f"w_lib_{tenant_id}"
    # 幂等：再取一次不会多建
    again = client.get("/api/library/default", headers=headers).json()
    assert again["world_id"] == libs[0]["world_id"]


def test_import_auto_joins_default_library(client):
    _, tenant_id, headers = _new_user(client)
    wid = client.get("/api/library/default", headers=headers).json()["world_id"]
    imp = _import_md(client, headers, tenant_id)
    assert imp["ok"], imp
    assert imp["world_id"] == wid
    files = client.get(f"/api/worlds/{wid}/library/files", headers=headers).json()
    assert any(f["id"] == imp["file_id"] for f in files), files
    ov = client.get(f"/api/worlds/{wid}/library", headers=headers).json()
    assert ov["stats"]["files"] >= 1
    assert ov["settings"]["is_default_library"] == 1
    assert ov["settings"]["kind"] == "library"
    assert ov["world"]["world_id"] == wid


def test_search_and_ask_are_world_scoped(client):
    _, tenant_id, headers = _new_user(client)
    wid = client.get("/api/library/default", headers=headers).json()["world_id"]
    imp = _import_md(client, headers, tenant_id, "# A\n紫色彗星只出现在这个星球。\n")
    assert client.get(f"/api/worlds/{wid}/library/files", headers=headers).json()

    sr = client.post(f"/api/worlds/{wid}/library/search",
                     json={"query": "紫色彗星"}, headers=headers).json()
    assert sr["hits"], sr
    assert all(h["file_id"] == imp["file_id"] for h in sr["hits"])

    ar = client.post(f"/api/worlds/{wid}/library/ask",
                     json={"query": "紫色彗星在哪"}, headers=headers).json()
    assert ar["world_id"] == wid and ar["answer"]
    assert ar["sources"] and ar["sources"][0]["file_id"] == imp["file_id"]

    # 另一个世界不应该命中
    other = client.post("/api/worlds",
                        json={"name": "别人家", "visibility": "private"},
                        headers=headers).json()
    sr2 = client.post(f"/api/worlds/{other['world_id']}/library/search",
                      json={"query": "紫色彗星"}, headers=headers).json()
    assert sr2["hits"] == []


def test_remove_keeps_file_and_fork_copies_refs(client):
    _, tenant_id, headers = _new_user(client)
    wid = client.get("/api/library/default", headers=headers).json()["world_id"]
    imp = _import_md(client, headers, tenant_id)
    fid = imp["file_id"]

    rm = client.delete(f"/api/worlds/{wid}/library/files/{fid}", headers=headers).json()
    assert rm["removed"] is True
    assert client.get(f"/api/worlds/{wid}/library/files", headers=headers).json() == []
    # 文件本体仍在工作台
    ids = [f["id"] for f in client.get("/api/files/list?limit=200").json()]
    assert fid in ids

    # 加回后 Fork，引用清单被复制
    client.post(f"/api/worlds/{wid}/library/files", json={"file_id": fid}, headers=headers)
    fk = client.post(f"/api/worlds/{wid}/fork", json={"name": "图书馆副本"},
                     headers=headers).json()
    child = fk["world_id"]
    child_files = client.get(f"/api/worlds/{child}/library/files", headers=headers).json()
    assert [f["id"] for f in child_files] == [fid]
    child_ov = client.get(f"/api/worlds/{child}/library", headers=headers).json()
    assert child_ov["settings"]["kind"] == "fork"
    assert child_ov["settings"]["is_default_library"] == 0
