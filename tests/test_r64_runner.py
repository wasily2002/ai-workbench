"""R64.1：外部 runner + 断点续训的最小可信测试。

只测"状态机"和"接口形状"，不测真训练——真训练在这台机器上一段要 30 s 以上，
放进 pytest 会把整个测试进程一起拖进被回收的时间窗。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import lora_runner
from app.main import app


@pytest.fixture()
def client():
    return TestClient(app)


def _wipe(name: str) -> None:
    """测试用 run 别留在库里，否则页面和下一步会被它干扰。"""
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("DELETE FROM lora_runs WHERE name=?", (name,))
        conn.execute("DELETE FROM lora_adapters WHERE name=?", (name,))
        conn.commit()


def test_runs_api_shape(client):
    r = client.get("/api/lora/runs?limit=3")
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["runs"], list)
    for row in d["runs"]:
        for k in ("name", "target_steps", "done_steps", "seg", "status", "log"):
            assert k in row


def test_runner_task_api_reports_boolean(client):
    r = client.get("/api/lora/runner/task")
    assert r.status_code == 200
    d = r.json()
    assert d["task"] == lora_runner.TASK_NAME
    assert isinstance(d["installed"], bool)


def test_segment_state_accumulates_across_processes():
    """核心承诺：状态在库里，进程死了也能接着算。这里用手写 upsert 模拟"两个进程"。"""
    name = "wb-test-seg"
    _wipe(name)
    try:
        lora_runner._upsert(name, lora_runner.DEFAULT_BASE, 4, status="running", done_steps=0, seg=0)
        row = lora_runner.get_run(name)
        assert row["done_steps"] == 0 and row["seg"] == 0

        # 模拟第 1 段：+1 步，存成 seg01
        lora_runner._upsert(name, row["base_model"], 4, done_steps=1, seg=1,
                            adapter_dir=str(lora_runner.RUN_DIR / "fake-seg01"),
                            last_loss=1.2, status="running")
        row = lora_runner.get_run(name)
        assert row["done_steps"] == 1 and row["seg"] == 1 and row["last_loss"] == 1.2

        # 模拟第 2 段：接着累加到 2 步
        lora_runner._upsert(name, row["base_model"], 4, done_steps=2, seg=2, last_loss=0.9)
        row = lora_runner.get_run(name)
        assert row["done_steps"] == 2 and row["seg"] == 2
    finally:
        _wipe(name)


def test_run_segment_skips_when_already_done():
    name = "wb-test-done"
    _wipe(name)
    try:
        lora_runner._upsert(name, lora_runner.DEFAULT_BASE, 2, status="running",
                            done_steps=2, seg=2)
        res = lora_runner.run_segment(name, 2, steps=1)
        assert res.get("skipped") in ("already_done", "target_reached")
    finally:
        _wipe(name)


def test_append_log_keeps_tail():
    name = "wb-test-log"
    _wipe(name)
    try:
        lora_runner._upsert(name, lora_runner.DEFAULT_BASE, 1, status="running", done_steps=0, seg=0)
        for i in range(60):
            lora_runner._append_log(name, f"line {i}", keep=10)
        log = lora_runner.get_run(name)["log"]
        lines = [x for x in log.splitlines() if x.strip()]
        assert len(lines) == 10
        assert "line 59" in lines[-1] and "line 50" in lines[0]
    finally:
        _wipe(name)


def test_lock_excludes_second_runner_then_releases():
    lora_runner.RUN_DIR.mkdir(parents=True, exist_ok=True)
    if lora_runner.LOCK.exists():
        lora_runner.LOCK.unlink()
    assert lora_runner.acquire() is True
    # 同一 PID 再拿一次：锁里记的就是自己，按"上一段还活着"处理
    assert lora_runner.acquire() is False
    lora_runner.release()
    assert not lora_runner.LOCK.exists()


def test_remove_task_refuses_foreign_owner(monkeypatch):
    """R64.1 的真实事故：跑一次单元测试就把线上计划任务删了。

    现在 remove_task(owner=…) 必须先核对 task.json 里的归属，不是自己的就不动。
    """
    calls = []
    monkeypatch.setattr(lora_runner.subprocess, "run",
                        lambda *a, **k: calls.append(a) or type("R", (), {"returncode": 0})())
    lora_runner.RUN_DIR.mkdir(parents=True, exist_ok=True)
    lora_runner.TASK_FILE.write_text('{"name": "wb-r64b"}', encoding="utf-8")
    try:
        assert lora_runner.remove_task(owner="wb-test-finish") is False
        assert calls == [], "不该真去调 schtasks 删别人的调度"
        assert lora_runner.TASK_FILE.exists(), "别人的归属记录也不能清"

        assert lora_runner.remove_task(owner="wb-r64b") is True
        assert calls and calls[0][0][:2] == ["schtasks", "/Delete"]
    finally:
        lora_runner.TASK_FILE.unlink(missing_ok=True)


def test_gc_segs_keeps_only_latest(monkeypatch, tmp_path):
    """每段 13 MB，60 段 780 MB：只留最近 2 段，且绝不删当前段。"""
    monkeypatch.setattr(lora_runner, "ADAPTER_ROOT", tmp_path, raising=False)
    import app.lora_train as lt
    monkeypatch.setattr(lt, "ADAPTER_ROOT", tmp_path, raising=False)
    name = "wb-gc"
    for i in (1, 2, 3, 4):
        d = tmp_path / f"{name}-seg{i:02d}"
        d.mkdir()
        (d / "adapter_model.safetensors").write_bytes(b"x" * 32)
    keep = str(tmp_path / f"{name}-seg04")
    assert lora_runner._gc_segs(name, keep=2, protect=keep) == 2
    left = sorted(p.name for p in tmp_path.glob(f"{name}-seg*"))
    assert left == [f"{name}-seg03", f"{name}-seg04"]


def test_gc_never_deletes_current_seg(monkeypatch, tmp_path):
    import app.lora_train as lt
    monkeypatch.setattr(lt, "ADAPTER_ROOT", tmp_path, raising=False)
    name = "wb-gc2"
    for i in (1, 2, 3):
        (tmp_path / f"{name}-seg{i:02d}").mkdir()
    # keep=0 也不许把保护段删掉
    lora_runner._gc_segs(name, keep=0, protect=str(tmp_path / f"{name}-seg03"))
    assert (tmp_path / f"{name}-seg03").exists()


def test_finish_registers_adapter_and_marks_done(monkeypatch):
    """训满后必须落到 lora_adapters（页面/推理靠 name 选它），并标 done。"""
    from app import lora_train
    # 这条测试不许碰宿主机的计划任务（R64.1 就是在这里把线上调度删掉的）
    monkeypatch.setattr(lora_runner, "task_installed", lambda: False)
    monkeypatch.setattr(lora_runner, "remove_task", lambda **k: (_ for _ in ()).throw(
        AssertionError("没装任务时不该去删任务")))
    name = "wb-test-finish"
    _wipe(name)
    try:
        lora_runner._upsert(name, lora_runner.DEFAULT_BASE, 2, status="running",
                            done_steps=2, seg=2, last_loss=0.42,
                            adapter_dir=str(lora_runner.RUN_DIR / "fake-seg02"))
        lora_runner._finish(name, 2)
        row = lora_runner.get_run(name)
        assert row["status"] == "done"
        ad = lora_train.get_adapter(name)
        assert ad is not None and ad["steps"] == 2
    finally:
        _wipe(name)


def test_once_endpoint_rejects_unknown_when_locked(client):
    """锁被占时 /once 不能去抢训练，只能老实回 skipped。"""
    import json
    import os
    import time

    lora_runner.RUN_DIR.mkdir(parents=True, exist_ok=True)
    # 用一个"确实活着"的 pid，否则 acquire() 会当成被强杀的旧锁直接抢占，进而真跑一段训练
    lora_runner.LOCK.write_text(json.dumps({"pid": os.getpid(), "ts": time.time()}), encoding="utf-8")
    try:
        r = client.post("/api/lora/runs/wb-nobody/once", json={"name": "wb-nobody", "steps": 1})
        assert r.status_code == 200
        assert r.json().get("skipped") == "locked"
    finally:
        lora_runner.LOCK.unlink(missing_ok=True)
