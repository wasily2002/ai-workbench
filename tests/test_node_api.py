"""P6-3 节点契约：/node/info · /node/peers · /node/fetch · /node/announce。"""
import hashlib
import os
import tempfile
import uuid


def _new_user(client):
    u = f"node_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login",
                      json={"username": u, "password": "pass1234"}).json()["token"]
    return u, tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def test_node_info(client):
    r = client.get("/node/info")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["protocol"] == "wb-node/1"
    assert d["node_id"]
    assert set(["worlds", "files", "chunks", "blobs"]) <= set(d["counts"])
    assert "node/fetch" in d["capabilities"]
    assert d["schema"]["max_version"]


def test_node_announce_and_peers(client):
    node_id = f"n_{uuid.uuid4().hex[:8]}"
    r = client.post("/node/announce", json={"node_id": node_id, "endpoint": "http://127.0.0.1:5999"})
    assert r.status_code == 200, r.text
    peers = client.get("/node/peers").json()["peers"]
    got = [p for p in peers if p["node_id"] == node_id]
    assert got and got[0]["status"] == "online"
    # 坏的 endpoint 要被拒
    bad = client.post("/node/announce", json={"node_id": "x", "endpoint": "ftp://nope"})
    assert bad.status_code == 400


def test_node_fetch_roundtrip(client):
    _, tenant_id, headers = _new_user(client)
    content = f"# 节点契约\n按 cid 取回的内容必须字节一致 {uuid.uuid4().hex}\n".encode()
    p = tempfile.mktemp(suffix=".md")
    with open(p, "wb") as f:
        f.write(content)
    try:
        up = client.post("/api/files/import",
                         json={"path": p, "source_type": "test", "tenant_id": tenant_id},
                         headers=headers)
        assert up.status_code == 200, up.text
        cid = up.json()["sha"]
    finally:
        try:
            os.remove(p)
        except OSError:
            pass

    assert cid == hashlib.sha256(content).hexdigest()
    r = client.get(f"/node/fetch?cid={cid}")
    assert r.status_code == 200, r.text
    assert r.content == content
    assert r.headers["x-content-sha256"] == cid

    # 非法 cid / 不存在的 cid
    assert client.get("/node/fetch?cid=abc").status_code == 400
    assert client.get("/node/fetch?cid=" + "0" * 64).status_code == 404
