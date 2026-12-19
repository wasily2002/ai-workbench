"""P4：去中心化 registry（sha256 / Ed25519 验签 / 解包安全 / 安装）。"""
import hashlib
import json
import os
import shutil
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "workbench-registry")


def _new_user(client):
    u = f"mkt_{uuid.uuid4().hex[:6]}"
    client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return tok


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def _copy_registry(tmp_path, mutate=None):
    d = tmp_path / "reg"
    shutil.copytree(REG, d)
    reg = json.load(open(d / "registry.json", encoding="utf-8"))
    if mutate:
        mutate(reg)
    json.dump(reg, open(d / "registry.json", "w", encoding="utf-8"), ensure_ascii=False)
    return str(d / "registry.json")


def test_registry_list_default(client):
    tok = _new_user(client)
    r = client.get("/api/plugins/registry", headers=_h(tok))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] and d["items"]
    assert d["require_signature"] is True
    assert any(i["id"] == "sim.demo" for i in d["items"])


def test_registry_install_signed(client):
    tok = _new_user(client)
    r = client.post("/api/plugins/registry/install", json={"plugin_id": "sim.demo"}, headers=_h(tok))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] and d["signed"] is True and len(d["sha256"]) == 64

    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT manifest_json, source FROM plugins WHERE plugin_id='sim.demo'").fetchone()
    assert row is not None
    mf = json.loads(row["manifest_json"])
    assert os.path.isabs(mf["entry"]) and "workbench" in mf["entry"].replace("\\", "/")
    assert row["source"].startswith("registry:")


def test_registry_sha_mismatch(client, tmp_path):
    def bad(reg):
        reg["plugins"][0]["versions"][0]["sha256"] = "0" * 64
    src = _copy_registry(tmp_path, bad)
    tok = _new_user(client)
    r = client.post("/api/plugins/registry/install",
                    json={"plugin_id": "sim.demo", "source": src}, headers=_h(tok))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error"] == "sha256_mismatch"


def test_registry_bad_signature(client, tmp_path):
    def bad(reg):
        v = reg["plugins"][0]["versions"][0]
        v["signature"] = "ab" * 64
    src = _copy_registry(tmp_path, bad)
    tok = _new_user(client)
    r = client.post("/api/plugins/registry/install",
                    json={"plugin_id": "sim.demo", "source": src}, headers=_h(tok))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error"] == "signature_invalid"


def test_registry_missing_signature(client, tmp_path):
    def bad(reg):
        reg["plugins"][0]["versions"][0].pop("signature", None)
    src = _copy_registry(tmp_path, bad)
    tok = _new_user(client)
    r = client.post("/api/plugins/registry/install",
                    json={"plugin_id": "sim.demo", "source": src}, headers=_h(tok))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error"] == "signature_missing"


def test_registry_unsafe_zip(client, tmp_path):
    d = tmp_path / "unsafe"
    d.mkdir()
    zpath = d / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("manifest.json", "{}")
        z.writestr("../evil.py", "print(1)")
    raw = zpath.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    reg = {
        "name": "unsafe", "require_signature": False,
        "plugins": [{"id": "sim.evil", "name": "evil", "type": "sim",
                     "versions": [{"version": "1.0.0", "url": "evil.zip", "sha256": sha}]}],
    }
    rp = d / "registry.json"
    json.dump(reg, open(rp, "w", encoding="utf-8"))
    tok = _new_user(client)
    r = client.post("/api/plugins/registry/install",
                    json={"plugin_id": "sim.evil", "source": str(rp)}, headers=_h(tok))
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["error"] == "package_unsafe_path"


def test_signature_payload_shape():
    from app.plugin_registry import signature_payload
    assert signature_payload("sim.demo", "0.1.0", "abc") == b"sim.demo@0.1.0:abc"
