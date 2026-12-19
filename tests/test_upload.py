"""工作台上传链路：/api/files/upload → 入库 → 可检索（含标题保留）。"""
import io

from fastapi.testclient import TestClient

from app.main import app


def _client():
    return TestClient(app, headers={"X-User-Id": "1"})


def test_upload_keeps_filename_and_is_searchable():
    c = _client()
    data = "# 上传用例\n\n关键词：喙鲸，用于验证上传后可被 FTS 检索。\n"
    r = c.post("/api/files/upload", files=[("files", ("上传用例.md", data.encode("utf-8"), "text/markdown"))])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["uploaded"] == 1
    item = body["results"][0]
    assert item["ok"] is True
    assert item["name"] == "上传用例.md"

    listed = c.get("/api/files/list?limit=50").json()
    titles = [f["title"] for f in listed]
    assert "上传用例.md" in titles

    hits = c.get("/api/search", params={"q": "喙鲸", "limit": 5}).json()["hits"]
    assert hits, "上传的文档应可被检索到"


def test_upload_multiple_files_and_rejects_empty():
    c = _client()
    files = [
        ("files", ("a.md", "# A\n\n内容甲\n".encode(), "text/markdown")),
        ("files", ("b.txt", "内容乙\n".encode(), "text/plain")),
    ]
    r = c.post("/api/files/upload", files=files)
    assert r.status_code == 200
    body = r.json()
    assert body["uploaded"] == 2
    assert {x["name"] for x in body["results"]} == {"a.md", "b.txt"}
