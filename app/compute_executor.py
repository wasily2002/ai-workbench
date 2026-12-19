"""算力任务执行器：向 provider 投递 payload、回收结果并计费。

未配置真实 provider endpoint 时走本地 mock 执行（返回结果 hash + 计量），
保证整条"任务→执行→计费→争议"链路可跑通。
"""
import hashlib
import json
import urllib.request
from datetime import datetime, timezone

from app.compute_scheduler import release_provider
from app.config import settings
from app.cross_border import guard_endpoint
from app.db import get_conn


def _call_provider(provider, payload):
    if not provider.get("endpoint"):
        body = json.dumps(payload or {}, ensure_ascii=False).encode()
        return {"ok": True, "mode": "local_mock",
                "result_hash": hashlib.sha256(body).hexdigest(),
                "units": max(1, len(body) // 1024)}
    guard_endpoint(provider["endpoint"])
    headers = {"Content-Type": "application/json"}
    if settings.COMPUTE_PROVIDER_TOKEN:
        headers["Authorization"] = f"Bearer {settings.COMPUTE_PROVIDER_TOKEN}"
    req = urllib.request.Request(provider["endpoint"], data=json.dumps(payload or {}).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def run_task(task_id):
    with get_conn() as conn:
        task = conn.execute("SELECT * FROM compute_tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            return {"ok": False, "reason": "task_not_found"}
        if task["status"] in ("succeeded", "running"):
            return {"ok": True, "status": task["status"], "idempotent": True}
        provider = conn.execute("SELECT * FROM compute_providers WHERE id=?", (task["provider_id"],)).fetchone()
        if not provider:
            return {"ok": False, "reason": "provider_not_found"}
        conn.execute("UPDATE compute_tasks SET status='running' WHERE id=?", (task_id,))
        conn.commit()
        provider = dict(provider)

    try:
        try:
            payload = json.loads(task["payload_json"]) if task["payload_json"] else {}
        except (TypeError, ValueError):
            # 老数据里 payload_json 存的是裸 job_type 字符串，不能因此判失败
            payload = {"raw": task["payload_json"]}
        result = _call_provider(provider, payload)
    except Exception as e:
        with get_conn() as conn:
            conn.execute("UPDATE compute_tasks SET status='failed', last_error=? WHERE id=?", (str(e), task_id))
            conn.execute("UPDATE compute_jobs SET status='failed' WHERE id=?", (task["job_id"],))
            conn.commit()
        release_provider(provider["id"])
        return {"ok": False, "reason": f"provider_error:{e}"}

    units = int(result.get("units", 1))
    amount = round(float(provider.get("price_per_unit") or 0) * units, 4)
    billing = {"provider_id": provider["id"], "units": units, "unit_price": provider.get("price_per_unit"),
               "amount": amount, "currency": "CNY"}
    with get_conn() as conn:
        conn.execute("UPDATE compute_tasks SET status='succeeded', result_json=?, finished_at=datetime('now') WHERE id=?",
                     (json.dumps(result, ensure_ascii=False), task_id))
        conn.execute("UPDATE compute_jobs SET status='succeeded', result_json=?, billing_json=? WHERE id=?",
                     (json.dumps(result, ensure_ascii=False), json.dumps(billing, ensure_ascii=False), task["job_id"]))
        conn.commit()
    release_provider(provider["id"])
    return {"ok": True, "task_id": task_id, "units": units, "amount": amount}


def run_queued(limit=5):
    with get_conn() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM compute_tasks WHERE status='queued' ORDER BY id ASC LIMIT ?", (limit,)).fetchall()]
    return [run_task(i) for i in ids]
