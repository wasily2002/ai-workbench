import asyncio, json, logging
from app.db import get_conn

logger = logging.getLogger("workbench.outbox")


def enqueue(type_, payload, priority=0):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO outbox(type, payload_json, priority) VALUES (?,?,?)",
                           (type_, json.dumps(payload, ensure_ascii=False), priority))
        conn.commit()
        return cur.lastrowid


async def outbox_worker(interval=5):
    while True:
        try:
            drain_once()
        except Exception:
            logger.exception("outbox loop error")
        await asyncio.sleep(interval)


def drain_once(limit=20):
    """把一批 pending 消息投递掉（后台任务与手动补偿共用）。"""
    done = failed = 0
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM outbox WHERE status='pending' ORDER BY priority DESC, id ASC LIMIT ?", (limit,)
        ).fetchall()
        for r in rows:
            payload = json.loads(r["payload_json"] or "{}")
            try:
                _handle(r["type"], payload)
                conn.execute("UPDATE outbox SET status='done', updated_at=datetime('now') WHERE id=?", (r["id"],))
                done += 1
            except Exception as e:
                conn.execute(
                    "UPDATE outbox SET retry_count=retry_count+1, last_error=?, updated_at=datetime('now') WHERE id=?",
                    (str(e), r["id"]))
                failed += 1
        conn.commit()
    return {"done": done, "failed": failed}


def _handle(type_, payload):
    if type_ == "index":
        from app.indexer import index_file
        index_file(payload["file_id"], payload["version_id"], payload["blob_sha"], payload["text"])
