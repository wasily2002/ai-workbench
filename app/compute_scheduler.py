"""算力市场调度：把 compute_jobs 拆成 compute_tasks 并按价格/负载择优分配。"""
import json

from app.config import settings
from app.db import get_conn


def _pick_provider(conn, capability=""):
    rows = conn.execute(
        """SELECT * FROM compute_providers
           WHERE status='online' AND (current_load < max_concurrency)
           ORDER BY price_per_unit ASC, current_load ASC""").fetchall()
    for r in rows:
        if capability and capability not in (r["capability"] or ""):
            continue
        return dict(r)
    return None


def schedule_job(job_id, capability=""):
    with get_conn() as conn:
        job = conn.execute("SELECT * FROM compute_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return {"ok": False, "reason": "job_not_found"}
        existing = conn.execute(
            "SELECT id, status FROM compute_tasks WHERE job_id=? AND status IN ('queued','running')",
            (job_id,)).fetchone()
        if existing:
            return {"ok": True, "task_id": existing["id"], "status": existing["status"], "idempotent": True}
        provider = _pick_provider(conn, capability or job["job_type"] or "")
        if not provider:
            conn.execute("UPDATE compute_jobs SET status='pending_provider' WHERE id=?", (job_id,))
            conn.commit()
            return {"ok": False, "reason": "no_provider_available"}
        bid = float(provider["price_per_unit"] or 0)
        # payload 必须是 JSON：此前直接把 job_type 字符串塞进 payload_json，
        # executor 的 json.loads 必然抛错，任务一律 failed（切片 6 抓到）。
        payload = json.dumps({"job_type": job["job_type"], "dataset_id": job["dataset_id"]},
                             ensure_ascii=False)
        cur = conn.execute(
            "INSERT INTO compute_tasks(job_id, provider_id, status, bid, payload_json) VALUES (?,?, 'queued', ?, ?)",
            (job_id, provider["id"], bid, payload))
        conn.execute("UPDATE compute_jobs SET status='scheduled' WHERE id=?", (job_id,))
        conn.execute("UPDATE compute_providers SET current_load=current_load+1 WHERE id=?", (provider["id"],))
        conn.commit()
    return {"ok": True, "task_id": cur.lastrowid, "provider_id": provider["id"], "bid": bid}


def requeue_failed(max_retry=3):
    with get_conn() as conn:
        rows = conn.execute("SELECT id, retry_count, provider_id FROM compute_tasks WHERE status='failed'").fetchall()
        n = 0
        for r in rows:
            if (r["retry_count"] or 0) >= max_retry:
                continue
            conn.execute("UPDATE compute_tasks SET status='queued', retry_count=retry_count+1 WHERE id=?", (r["id"],))
            n += 1
        conn.commit()
    return {"requeued": n}


def release_provider(provider_id):
    with get_conn() as conn:
        conn.execute("UPDATE compute_providers SET current_load=MAX(current_load-1, 0) WHERE id=?", (provider_id,))
        conn.commit()
