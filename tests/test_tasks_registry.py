"""切片 3：后台任务注册表（架构师口径 4+ 项，现 7 项）。"""
from app.tasks_boot import TASKS
from app.tasks_api import registered


def test_tasks_registered_count():
    data = registered()
    assert data["count"] >= 7
    names = {t["name"] for t in data["tasks"]}
    for expected in ("settlement_reconcile", "redflush_retry", "retention_purge",
                     "compute_dispute_auto", "outbox_dispatch", "anchor_retry", "wal_checkpoint"):
        assert expected in names


def test_every_task_target_importable():
    """每个 target 都必须能被解析成可调用对象，否则起服务时才会炸。"""
    import importlib

    for name, target, delay in TASKS:
        mod, attr = target.split(":")
        fn = getattr(importlib.import_module(mod), attr)
        assert callable(fn), f"{name} 的 target 不可调用"
        assert isinstance(delay, int) and delay >= 0


def test_outbox_drain_and_anchor_retry_are_callable():
    from app.anchor import anchor_pending
    from app.outbox import drain_once

    r = drain_once()
    assert set(r) == {"done", "failed"}
    a = anchor_pending(limit=1)
    assert "anchored" in a and "scanned" in a


def test_tasks_endpoint_shape(client):
    body = client.get("/api/tasks/registered").json()
    assert body["count"] == len(body["tasks"])
    assert all("started" in t for t in body["tasks"])
