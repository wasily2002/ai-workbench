from fastapi import APIRouter

from app.db import get_conn
from app.tasks_boot import TASKS, _tasks

router = APIRouter()


@router.get("/api/tasks/status")
def status():
    with get_conn() as conn:
        return {
            "outbox_pending": conn.execute("SELECT COUNT(*) FROM outbox WHERE status='pending'").fetchone()[0],
            "settlement_submitted": conn.execute("SELECT COUNT(*) FROM settlement_batches WHERE status='submitted'").fetchone()[0],
            "redflush_pending": conn.execute("SELECT COUNT(*) FROM invoices WHERE status='issued' AND red_flush_reason IS NOT NULL").fetchone()[0],
            "retention_due": conn.execute("SELECT COUNT(*) FROM personal_data_retention WHERE expires_at<datetime('now')").fetchone()[0],
        }


@router.get("/api/tasks/registered")
def registered():
    """后台任务注册表：name / target / 首次延迟 / 协程是否在跑。"""
    running = {t.get_name(): (not t.done()) for t in _tasks}
    items = [{"name": name, "target": target, "first_delay_seconds": delay,
              "started": running.get(name, False)} for name, target, delay in TASKS]
    return {"count": len(items), "running": sum(1 for i in items if i["started"]), "tasks": items}
