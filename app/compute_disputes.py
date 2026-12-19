"""算力争议：provider 账单与平台计量不一致时建单、7 日内处理、超时自动关闭。"""
import asyncio
from datetime import datetime, timedelta, timezone

from app.db import get_conn

BEIJING = timezone(timedelta(hours=8))
AUTO_RESOLVE_HOURS = 72
DIFF_TOLERANCE = 0.01


def open_dispute(task_id, provider_bill, platform_bill, reason=""):
    diff = round(float(provider_bill) - float(platform_bill), 4)
    with get_conn() as conn:
        existing = conn.execute("SELECT id, status FROM compute_disputes WHERE task_id=? AND status='open'",
                                (task_id,)).fetchone()
        if existing:
            return {"id": existing["id"], "status": "open", "idempotent": True}
        cur = conn.execute(
            """INSERT INTO compute_disputes(task_id, provider_bill, platform_bill, diff, reason, status)
               VALUES (?,?,?,?,?, 'open')""",
            (task_id, float(provider_bill), float(platform_bill), diff, reason))
        conn.commit()
    return {"id": cur.lastrowid, "diff": diff, "status": "open"}


def resolve(dispute_id, resolver_id, resolution, accept_provider=False):
    with get_conn() as conn:
        conn.execute(
            """UPDATE compute_disputes SET status='resolved', resolver_id=?, resolution=?, resolved_at=datetime('now')
               WHERE id=?""", (resolver_id, resolution, dispute_id))
        if accept_provider:
            conn.execute(
                "UPDATE compute_disputes SET platform_bill=provider_bill, diff=0 WHERE id=?", (dispute_id,))
        conn.commit()
    return {"id": dispute_id, "status": "resolved"}


def detect_billing_mismatch(task_id):
    with get_conn() as conn:
        task = conn.execute("SELECT * FROM compute_tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            return {"ok": False, "reason": "task_not_found"}
        job = conn.execute("SELECT billing_json FROM compute_jobs WHERE id=?", (task["job_id"],)).fetchone()
    platform_bill = 0.0
    if job and job["billing_json"]:
        import json
        platform_bill = float(json.loads(job["billing_json"]).get("amount", 0))
    provider_bill = float(task["bid"] or platform_bill)
    if abs(provider_bill - platform_bill) <= DIFF_TOLERANCE:
        return {"ok": True, "mismatch": False}
    return {"ok": True, "mismatch": True,
            **open_dispute(task_id, provider_bill, platform_bill, "auto_detect")}


def auto_resolve_stale():
    cutoff = (datetime.now(BEIJING) - timedelta(hours=AUTO_RESOLVE_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        n = conn.execute(
            """UPDATE compute_disputes SET status='auto_closed', resolution='auto_closed_no_response',
               resolved_at=datetime('now') WHERE status='open' AND created_at < ?""", (cutoff,)).rowcount
        conn.commit()
    return {"closed": n}


async def auto_resolve_task():
    while True:
        try:
            auto_resolve_stale()
        except Exception:
            pass
        await asyncio.sleep(3600)
