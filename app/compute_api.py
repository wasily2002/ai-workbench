from fastapi import APIRouter, HTTPException

import json
from datetime import datetime, timezone

from app.compute_disputes import open_dispute, resolve
from app.compute_executor import run_queued, run_task
from app.compute_scheduler import requeue_failed, schedule_job
from app.db import get_conn

router = APIRouter()


@router.post("/api/compute/providers")
def register_provider(body: dict):
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO compute_providers(name, capability, endpoint, price_per_unit, public_key, max_concurrency)
               VALUES (?,?,?,?,?,?)""",
            (body.get("name", ""), body.get("capability", ""), body.get("endpoint", ""),
             float(body.get("price_per_unit", 0)), body.get("public_key", ""),
             int(body.get("max_concurrency", 1))))
        conn.commit()
    return {"id": cur.lastrowid}


@router.get("/api/compute/providers")
def list_providers():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM compute_providers ORDER BY id DESC").fetchall()]


@router.post("/api/compute/jobs")
def create_job(body: dict):
    with get_conn() as conn:
        dataset_id = body.get("dataset_id")
        if dataset_id:
            ds = conn.execute("SELECT registration_status FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if not ds:
                raise HTTPException(404, "dataset_not_found")
            if ds["registration_status"] != "registered":
                raise HTTPException(403, "dataset_not_registered")
        cur = conn.execute("INSERT INTO compute_jobs(dataset_id, job_type, status) VALUES (?,?, 'queued')",
                           (dataset_id, body.get("job_type", "generic")))
        conn.commit()
    return {"id": cur.lastrowid, "status": "queued"}


@router.post("/api/compute/jobs/{job_id}/schedule")
def api_schedule(job_id: int, body: dict | None = None):
    return schedule_job(job_id, (body or {}).get("capability", ""))


@router.post("/api/compute/tasks/{task_id}/run")
def api_run(task_id: int):
    return run_task(task_id)


@router.post("/api/compute/run-queued")
def api_run_queued(body: dict | None = None):
    return {"results": run_queued(int((body or {}).get("limit", 5)))}


@router.post("/api/compute/requeue")
def api_requeue():
    return requeue_failed()


@router.get("/api/compute/jobs")
def list_jobs():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM compute_jobs ORDER BY id DESC LIMIT 100").fetchall()]


def _job_report(conn, job_id):
    """把 job 下的任务聚合成一份可交差的报告（不落库，读时算）。"""
    job = conn.execute("SELECT * FROM compute_jobs WHERE id=?", (job_id,)).fetchone()
    if not job:
        return None
    tasks = [dict(r) for r in conn.execute(
        "SELECT id, provider_id, status, bid, payload_json, result_json, last_error, retry_count, finished_at "
        "FROM compute_tasks WHERE job_id=? ORDER BY id", (job_id,)).fetchall()]
    results, task_units, task_amount = [], 0, 0.0
    for t in tasks:
        if not t["result_json"]:
            continue
        try:
            res = json.loads(t["result_json"])
        except Exception:
            continue
        units = int(res.get("units") or 0)
        task_units += units
        task_amount += round(float(t["bid"] or 0) * units, 4)
        if res.get("result_hash"):
            results.append({"task_id": t["id"], "result_hash": res["result_hash"], "mode": res.get("mode")})
    # 计费以 job.billing_json 为准（executor 结算时写入）；缺失时回落到任务明细累加
    billing = {}
    if job["billing_json"]:
        try:
            billing = json.loads(job["billing_json"])
        except Exception:
            billing = {}
    failed = [t["id"] for t in tasks if t["status"] == "failed"]
    return {
        "job_id": job_id,
        "job_type": job["job_type"],
        "dataset_id": job["dataset_id"],
        "status": job["status"],
        "tasks": tasks,
        "totals": {
            "tasks": len(tasks),
            "succeeded": sum(1 for t in tasks if t["status"] == "succeeded"),
            "failed": len(failed),
            "units": int(billing.get("units") or task_units),
            "amount": billing.get("amount", round(task_amount, 4)),
            "currency": billing.get("currency", "CNY"),
            "failed_task_ids": failed,
        },
        "results": results,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


@router.get("/api/compute/jobs/{job_id}/report")
def job_report(job_id: int):
    with get_conn() as conn:
        rep = _job_report(conn, job_id)
    if not rep:
        raise HTTPException(404, "job_not_found")
    return rep


@router.post("/api/compute/jobs/{job_id}/dispatch")
def api_dispatch(job_id: int, body: dict | None = None):
    """派发：没有任务就先 schedule，再把该 job 下所有 queued 任务跑掉，最后回报告。

    幂等：已 succeeded 的 job 再调一次不会重复计费（executor 对 succeeded/running 直接返回）。
    """
    body = body or {}
    with get_conn() as conn:
        job = conn.execute("SELECT * FROM compute_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "job_not_found")
        has_task = conn.execute("SELECT id FROM compute_tasks WHERE job_id=? LIMIT 1", (job_id,)).fetchone()
    scheduled = None
    if not has_task:
        scheduled = schedule_job(job_id, body.get("capability", ""))
        if not scheduled.get("ok"):
            return {"ok": False, **scheduled,
                    "report": _report_or_none(job_id)}
    with get_conn() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM compute_tasks WHERE job_id=? AND status IN ('queued','failed') ORDER BY id",
            (job_id,)).fetchall()]
    runs = [run_task(i) for i in ids]
    with get_conn() as conn:
        rep = _job_report(conn, job_id)
    return {"ok": all(r.get("ok") for r in runs) if runs else False,
            "scheduled": scheduled, "runs": runs, "report": rep}


def _report_or_none(job_id):
    with get_conn() as conn:
        return _job_report(conn, job_id)


@router.get("/api/compute/tasks")
def list_tasks():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM compute_tasks ORDER BY id DESC LIMIT 100").fetchall()]


@router.post("/api/compute/disputes")
def api_open_dispute(body: dict):
    return open_dispute(body["task_id"], body.get("provider_bill", 0), body.get("platform_bill", 0),
                        body.get("reason", ""))


@router.post("/api/compute/disputes/{dispute_id}/resolve")
def api_resolve(dispute_id: int, body: dict):
    return resolve(dispute_id, body.get("resolver_id", 0), body.get("resolution", ""),
                   bool(body.get("accept_provider")))


@router.get("/api/compute/disputes")
def list_disputes():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM compute_disputes ORDER BY id DESC LIMIT 100").fetchall()]
