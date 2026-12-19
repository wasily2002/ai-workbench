"""日常维护任务：WAL checkpoint、变更量统计，长跑时保证 db 不无限膨胀。"""
import logging

from app.db import get_conn

logger = logging.getLogger("workbench.maintenance")


def checkpoint():
    with get_conn() as conn:
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return {"ok": True}
        except Exception as e:  # 非 WAL 模式或并发写时会失败，不致命
            return {"ok": False, "reason": str(e)}


async def checkpoint_task():
    import asyncio
    while True:
        try:
            res = checkpoint()
            if not res.get("ok"):
                logger.warning("wal checkpoint skipped: %s", res.get("reason"))
        except Exception:
            logger.exception("checkpoint task error")
        await asyncio.sleep(3600)
