"""P7-1 文件查看器：能力协商 / 缺插件自动安装 / 原文直链 / 正文抽取。"""
import io
import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.viewer import pick_viewer


def _new_user(client):
    u = f"vw_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _upload(client, headers, name, data, mime):
    r = client.post("/api/files/upload", files=[("files", (name, io.BytesIO(data), mime))], headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["uploaded"] == 1, body
    return body["results"][0]["file_id"]


def test_pick_viewer_matrix():
    assert pick_viewer("text/markdown", "a.md", 10)["plugin_id"] == "view.text"
    assert pick_viewer("image/png", "a.png", 10)["plugin_id"] == "view.image"
    assert pick_viewer("application/pdf", "a.pdf", 10)["plugin_id"] == "view.pdf"
    assert pick_viewer("text/csv", "a.csv", 10)["plugin_id"] == "view.sheet"
    # MIME 不可信时按扩展名判定
    assert pick_viewer("application/octet-stream", "a.png", 10)["plugin_id"] == "view.image"
    assert pick_viewer("", "a.docx", 10)["plugin_id"] == "view.office"
    # 未知二进制不伪造能力
    assert pick_viewer("application/zip", "a.zip", 10) is None


def test_view_plan_and_auto_install(client):
    tenant_id, h = _new_user(client)
    fid = _upload(client, h, "查看器用例.md", "# 标题\n\n正文一行\n".encode(), "text/markdown")

    plan = client.get(f"/api/files/{fid}/view-plan", headers=h).json()
    assert plan["ok"] is True
    assert plan["viewer"]["plugin_id"] == "view.text"
    assert plan["raw_url"] == f"/api/files/{fid}/raw"

    r = client.post(f"/api/files/{fid}/view", json={"auto_install": True}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["viewer"]["mode"] == "text"
    assert body["installed"] is True and body["enabled"] is True
    assert body["auto_installed"] is True
    assert "installed" in body["install"]["actions"]

    # 再打开一次不应重复安装
    again = client.post(f"/api/files/{fid}/view", headers=h).json()
    assert again["auto_installed"] is False and again["needs_install"] is False


def test_raw_download_matches_sha(client):
    tenant_id, h = _new_user(client)
    data = "合规清单\nCE / EN71\n".encode()
    fid = _upload(client, h, "原文.md", data, "text/markdown")

    r = client.get(f"/api/files/{fid}/raw", headers=h)
    assert r.status_code == 200
    assert r.content == data
    assert r.headers["x-content-sha256"] == __import__("hashlib").sha256(data).hexdigest()

    alt = client.get(f"/api/files/{fid}/raw?download=1", headers=h)
    assert "attachment" in alt.headers["content-disposition"]


def test_text_extraction_and_cross_tenant_denied(client):
    tenant_a, ha = _new_user(client)
    tenant_b, hb = _new_user(client)
    fid = _upload(client, ha, "私有.md", "# 私有\n\n只有 A 能看\n".encode(), "text/markdown")

    body = client.get(f"/api/files/{fid}/text", headers=ha).json()
    assert "只有 A 能看" in body["text"] and body["chars"] > 0

    assert client.get(f"/api/files/{fid}/raw", headers=hb).status_code == 404
    assert client.get(f"/api/files/{fid}/view-plan", headers=hb).status_code == 404


def test_viewer_client_asset_served(client):
    r = client.get("/plugin-assets/viewer_client.js")
    assert r.status_code == 200
    assert "WBViewer" in r.text
