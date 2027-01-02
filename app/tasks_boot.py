import asyncio, logging
logger = logging.getLogger("workbench.tasks")
_tasks = []

TASKS = [
    ("settlement_reconcile", "app.settlement:settlement_reconcile_task", 60),
    ("redflush_retry", "app.refund:redflush_retry_task", 60),
    ("retention_purge", "app.retention:retention_purge_task", 300),
    ("compute_dispute_auto", "app.compute_disputes:auto_resolve_stale", 3600),
    # 以下 3 项为切片 3 补齐（手册只给了 4 项，架构师口径要求 "4+"）
    ("outbox_dispatch", "app.outbox:outbox_worker", 10),
    ("anchor_retry", "app.anchor:anchor_pending", 900),
    ("wal_checkpoint", "app.maintenance:checkpoint_task", 3600),
    # R248：邮箱驱动对话（按 settings 里的 interval_sec 自行节流，任务本身每轮都醒）
    ("mail_driver_sweep", "app.mail_driver:sweep", 90),
    # v5.0 L3：世界 tick（sim 插件，按 world_tick_state 节流）
    ("world_tick", "app.tasks_boot:world_tick_task", 10),
]

async def world_tick_task():
    """对所有启用 sim 插件的世界跑一次到期 tick；服务端是世界状态权威。"""
    from app.plugins import run_due_sims
    n = run_due_sims()
    try:
        from app.db import get_conn
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO task_heartbeats(task_name, status, beat_at) VALUES ('world_tick','ok',datetime('now')) "
                "ON CONFLICT(task_name) DO UPDATE SET status='ok', beat_at=datetime('now')")
            conn.commit()
    except Exception:
        pass
    return {"worlds_ticked": n}

async def _resolve(target):
    import importlib
    mod_name, attr = target.split(":")
    return getattr(importlib.import_module(mod_name), attr)

async def _wrap(name, target, first_delay):
    if first_delay > 0: await asyncio.sleep(first_delay)
    while True:
        try:
            fn = await _resolve(target)
            if asyncio.iscoroutinefunction(fn): await fn()
            else: fn()
        except asyncio.CancelledError: break
        except Exception as e: logger.exception("task %s error: %s", name, e)
        await asyncio.sleep(60)

async def start_all():
    for name, target, delay in TASKS:
        try:
            t = asyncio.create_task(_wrap(name, target, delay), name=name)
            _tasks.append(t)
            logger.info("background task registered: %s", name)
        except Exception as e:
            logger.exception("failed to register task %s: %s", name, e)

async def stop_all():
    for t in _tasks: t.cancel()
    if _tasks: await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
