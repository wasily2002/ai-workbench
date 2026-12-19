"""P7-2 AI 文件整理：建议可解释、dry_run 不落地、执行后可回溯、跨租户隔离。"""
import io
import uuid

from fastapi.testclient import TestClient

from app.main import app


def _new_user(client):
    u = f"org_{uuid.uuid4().hex[:6]}"
    r = client.post("/api/auth/register", json={"username": u, "password": "pass1234"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["tenant_id"]
    tok = client.post("/api/auth/login", json={"username": u, "password": "pass1234"}).json()["token"]
    return tenant_id, {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}


def _upload(client, headers, name, data, mime="text/markdown"):
    r = client.post("/api/files/upload", files=[("files", (name, io.BytesIO(data), mime))], headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["results"][0]["file_id"]


def test_analyze_reports_duplicate_and_untidy(client):
    tenant_id, h = _new_user(client)
    payload = "# 报价单\n\n客户价格清单\n".encode()
    a = _upload(client, h, "报价单 副本.md", payload)
    b = _upload(client, h, "报价单 副本 (1).md", payload)

    res = client.post("/api/ai/organize/analyze", json={"limit": 50}, headers=h).json()
    kinds = {it["kind"] for it in res["issues"]}
    assert "duplicate_content" in kinds and "untidy_title" in kinds
    dup = next(it for it in res["issues"] if it["kind"] == "duplicate_content")
    assert set(dup["file_ids"]) == {min(a, b)} and dup["keep_file_id"] == max(a, b)
    assert 0 < dup["confidence"] <= 1 and dup["reason"]
    for it in res["issues"]:
        assert it["id"].startswith("iss_") and it["reason"] and it["confidence"] > 0


def test_dry_run_changes_nothing_then_apply_works(client):
    tenant_id, h = _new_user(client)
    payload = "# 会议纪要\n\n周一例会\n".encode()
    a = _upload(client, h, "会议纪要 最终.md", payload)
    b = _upload(client, h, "会议纪要 最终 副本.md", payload)

    res = client.post("/api/ai/organize/analyze", json={}, headers=h).json()
    decisions = [{"action": it["action"]} for it in res["issues"]
                 if it["kind"] in ("duplicate_content", "untidy_title")]
    assert decisions

    dry = client.post("/api/ai/organize/apply", json={"decisions": decisions, "dry_run": True}, headers=h).json()
    assert dry["applied"] == len(decisions)
    titles = [f["title"] for f in client.get("/api/files/list?limit=50", headers=h).json()]
    assert "会议纪要 最终 副本.md" in titles, "dry_run 不应改库"

    real = client.post("/api/ai/organize/apply", json={"decisions": decisions}, headers=h).json()
    assert real["applied"] == len(decisions)
    titles = [f["title"] for f in client.get("/api/files/list?limit=50", headers=h).json()]
    assert "会议纪要 最终 副本.md" not in titles, "重复文件应被软删"
    assert "会议纪要.md" in titles, "标题应被规范化"

    runs = client.get("/api/ai/organize/runs", headers=h).json()["runs"]
    assert runs and runs[0]["mode"] == "apply" and runs[0]["applied"] == len(decisions)


def test_tag_and_fix_mime_actions(client):
    tenant_id, h = _new_user(client)
    fid = _upload(client, h, "客户台账.csv", "id,name\n1,Acme\n".encode(), "application/octet-stream")

    # 上传链路会按扩展名补 MIME，这里直接把 mime 打回笼统值，模拟旧数据/Windows 导入
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("UPDATE files SET mime='application/octet-stream' WHERE id=?", (fid,))
        conn.commit()

    res = client.post("/api/ai/organize/analyze", json={}, headers=h).json()
    kinds = {it["kind"] for it in res["issues"] if it["file_ids"] == [fid]}
    assert "missing_mime" in kinds and "untagged" in kinds
    decisions = [{"action": it["action"]} for it in res["issues"] if fid in it["file_ids"]]
    client.post("/api/ai/organize/apply", json={"decisions": decisions}, headers=h)

    got = [f for f in client.get("/api/files/list?limit=50", headers=h).json() if f["id"] == fid][0]
    assert got["mime"] == "text/csv"
    plan = client.get(f"/api/files/{fid}/view-plan", headers=h).json()
    assert plan["viewer"]["plugin_id"] in ("view.sheet", "view.text")


def test_isolated_between_tenants(client):
    tenant_a, ha = _new_user(client)
    tenant_b, hb = _new_user(client)
    _upload(client, ha, "A 的合同 副本.md", "# 合同\n".encode())

    res_b = client.post("/api/ai/organize/analyze", json={}, headers=hb).json()
    assert res_b["scanned"] == 0, "B 租户不应看到 A 的文件"
    assert client.get("/api/ai/organize/runs", headers=hb).json()["runs"] == []
