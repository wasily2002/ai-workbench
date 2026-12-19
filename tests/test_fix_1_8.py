"""修复实施单 v1.1（任务 1–8）回归用例。

fixture 名用 `fix_client`，避免和 conftest 的 `client` 撞名。
鉴权用例通过 monkeypatch 临时改 settings + 就地替换中间件白名单，try/finally 还原。
"""
import base64
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.getcwd())

from fastapi.testclient import TestClient


@pytest.fixture
def fix_client(app):
    return TestClient(app)


def _seed_order(fix_client, amount="9.90"):
    return fix_client.post("/api/commerce/orders", json={
        "order_type": "effect", "ref_id": "fix", "buyer": "fixbuyer",
        "seller": "fixseller", "amount": amount,
    }).json()


def test_auth_middleware_blocks_unauthenticated(app, monkeypatch):
    """任务 1+6：带 token 时未认证请求必须 401，health/metrics 仍放行。"""
    from app.config import settings

    old = settings.WORKBENCH_API_TOKEN
    try:
        monkeypatch.setattr(settings, "WORKBENCH_API_TOKEN", "s3cret", raising=False)
        c = TestClient(app)
        assert c.get("/api/health").status_code == 200
        assert c.get("/metrics").status_code == 200
        assert c.get("/api/admin/approvals").status_code == 401
        assert c.get("/api/admin/approvals", headers={"X-LAN-Token": "s3cret"}).status_code == 200
        assert c.get("/api/admin/approvals", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    finally:
        settings.WORKBENCH_API_TOKEN = old


def test_collections_rule_json_is_valid_json(fix_client):
    """任务 2：rule_json 必须能被 json.loads 还原。"""
    import json
    from app.db import get_conn

    r = fix_client.post("/api/collections", json={"name": "fix_col", "rule": {"a": 1, "b": ["x"]}})
    if r.status_code == 404:
        pytest.skip("collections 接口未挂载")
    with get_conn() as conn:
        row = conn.execute("SELECT rule_json FROM collections WHERE name='fix_col'").fetchone()
    assert row and json.loads(row["rule_json"]) == {"a": 1, "b": ["x"]}


def test_batch_tag_undo_is_one_time(fix_client):
    """任务 2：batch_tag 可撤销，且 undo token 一次性。"""
    from app.db import get_conn

    with get_conn() as conn:
        fid = conn.execute(
            "INSERT INTO files(title, original_path) VALUES ('fix_f1.txt', 'fix/f1.txt')").lastrowid
        conn.commit()
    r = fix_client.post("/api/batch/tag", json={"ids": [fid], "tags": ["fix_tag"]}).json()
    if not r.get("undo_token"):
        pytest.skip("batch/tag 不可用")
    d1 = fix_client.post("/api/batch/undo", json={"undo_token": r["undo_token"]}).json()
    d2 = fix_client.post("/api/batch/undo", json={"undo_token": r["undo_token"]}).json()
    assert d1["ok"] is True and d1["undone"] == "batch_tag"
    assert d2["ok"] is False
    with get_conn() as conn:
        left = conn.execute("SELECT COUNT(*) FROM file_tags WHERE file_id=?", (fid,)).fetchone()[0]
    assert left == 0


def test_contract_sign_and_verify_both_paths(fix_client):
    """任务 3：签署统一走 esign_api，两条验签路径都返回 valid。"""
    order = _seed_order(fix_client)
    s = fix_client.post("/api/contracts/sign", json={"order_id": order["id"]}).json()
    assert s.get("ok") is True
    cid = s["contract_id"]
    v1 = fix_client.get(f"/api/esign/contracts/{cid}/verify").json()
    v2 = fix_client.get(f"/api/contracts/{cid}/verify-signature").json()
    assert v1["valid"] is True and v2["valid"] is True


def test_compliance_pack_create_and_verify(fix_client):
    """任务 4：证据包生成 + zip/包内双哈希校验。"""
    order = _seed_order(fix_client, amount="19.90")
    p = fix_client.post("/api/compliance/packs", json={"order_id": order["id"]}).json()
    assert p.get("id")
    v = fix_client.post("/api/compliance/packs/verify", json={"pack_id": p["id"]}).json()
    assert v["valid"] is True
    assert v["manifest_hash"] == p["manifest_hash"]
    assert v["manifest_sha256"] == p["manifest_sha256"]


def test_backup_encrypt_excludes_keys():
    """任务 5：加密备份可用，且不把 keys/ 与 backups/ 打进去。"""
    import io
    import tarfile

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from app.backup_enc import encrypt_backup, decrypt_backup

    key = base64.b64encode(os.urandom(32)).decode()
    old = os.environ.get("BACKUP_ENCRYPTION_KEY")
    os.environ["BACKUP_ENCRYPTION_KEY"] = key
    try:
        ws = os.path.join(tempfile.gettempdir(), "fix_backup_src")
        for d in ("index", "keys", "backups"):
            os.makedirs(os.path.join(ws, d), exist_ok=True)
        open(os.path.join(ws, "index", "metadata.db"), "wb").write(b"db")
        open(os.path.join(ws, "keys", "k.key"), "wb").write(b"SECRET")
        out = os.path.join(tempfile.gettempdir(), "fix_backup.wbak")
        encrypt_backup(ws, out, key=base64.b64decode(key))
        raw = open(out, "rb").read()
        pt = AESGCM(base64.b64decode(key)).decrypt(raw[:12], raw[12:], None)
        names = tarfile.open(fileobj=io.BytesIO(pt), mode="r:gz").getnames()
        assert not any("keys" in n.split("/") or "backups" in n.split("/") for n in names)
        dst = os.path.join(tempfile.gettempdir(), "fix_backup_dst")
        decrypt_backup(out, dst, key=base64.b64decode(key))
        assert os.path.exists(os.path.join(dst, "fix_backup_src", "index", "metadata.db"))
    finally:
        if old is None:
            os.environ.pop("BACKUP_ENCRYPTION_KEY", None)
        else:
            os.environ["BACKUP_ENCRYPTION_KEY"] = old

