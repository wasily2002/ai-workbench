"""切片 6：算力 dispatch → execute → report 全链（本地 mock provider）。"""
import json

from app.db import get_conn


def _provider(client, **kw):
    body = {"name": "mock-p", "capability": "generic", "price_per_unit": 0.5, "max_concurrency": 4}
    body.update(kw)
    return client.post("/api/compute/providers", json=body).json()


def _job(client, **kw):
    body = {"job_type": "generic"}
    body.update(kw)
    return client.post("/api/compute/jobs", json=body).json()


def test_dispatch_runs_and_reports(client):
    _provider(client, name="mock-dispatch")
    job = _job(client)

    r = client.post(f"/api/compute/jobs/{job['id']}/dispatch", json={})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True, data
    rep = data["report"]
    assert rep["status"] == "succeeded"
    assert rep["totals"]["succeeded"] == 1
    assert rep["totals"]["failed"] == 0
    assert rep["totals"]["units"] >= 1
    assert rep["totals"]["amount"] > 0
    assert rep["totals"]["currency"] == "CNY"
    # 结果 hash 回填（本地 mock 走 sha256(payload)）
    assert rep["results"] and len(rep["results"][0]["result_hash"]) == 64

    # 报告端点与 dispatch 返回的一致
    r2 = client.get(f"/api/compute/jobs/{job['id']}/report")
    assert r2.status_code == 200
    assert r2.json()["totals"] == rep["totals"]

    # 幂等：再派发一次不会新增任务、不会重复计费
    r3 = client.post(f"/api/compute/jobs/{job['id']}/dispatch", json={})
    rep3 = r3.json()["report"]
    assert rep3["totals"]["tasks"] == rep["totals"]["tasks"]
    assert rep3["totals"]["amount"] == rep["totals"]["amount"]


def test_payload_is_json_not_bare_string(client):
    """老实现把 job_type 裸字符串写进 payload_json，executor 的 json.loads 必抛。"""
    _provider(client, name="mock-payload")
    with get_conn() as conn:
        job_id = conn.execute(
            "INSERT INTO compute_jobs(dataset_id, job_type, status) VALUES (NULL,'generic','queued')").lastrowid
        conn.commit()
    client.post(f"/api/compute/jobs/{job_id}/dispatch", json={})
    with get_conn() as conn:
        row = conn.execute("SELECT payload_json FROM compute_tasks WHERE job_id=?", (job_id,)).fetchone()
    assert row and json.loads(row["payload_json"])["job_type"] == "generic"


def test_dispatch_without_provider_returns_reason(client):
    with get_conn() as conn:
        conn.execute("UPDATE compute_providers SET status='offline'")
        conn.commit()
    job = _job(client, job_type="cap-xyz-不存在的能力")
    r = client.post(f"/api/compute/jobs/{job['id']}/dispatch", json={"capability": "cap-xyz-不存在的能力"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["reason"] == "no_provider_available"
    assert body["report"]["totals"]["tasks"] == 0
    with get_conn() as conn:  # 恢复，避免影响其他用例
        conn.execute("UPDATE compute_providers SET status='online'")
        conn.commit()


def test_report_unknown_job_404(client):
    assert client.get("/api/compute/jobs/99999999/report").status_code == 404
