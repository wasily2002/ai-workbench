"""R51：会话级模型。

要证明三件事，缺一不可：
1. 选中的模型**写进这条会话**，而不是全局——换个会话不受影响；
2. 这一轮对话**真的把这个模型名交给了推理层**（否则只是界面上写了个名字）；
3. 选了一个本机没有的权重时，如实报 404 / exists=false，不假装能用。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, ai_local
from app.db import get_conn


@pytest.fixture(autouse=True)
def _restore_runner():
    """测试里会动单例里的 llm/model 指针，跑完要还原，别污染后面的用例。"""
    llm, model, err = ai_local._runner.llm, ai_local._runner.model, ai_local._runner.error
    yield
    ai_local._runner.llm, ai_local._runner.model, ai_local._runner.error = llm, model, err


def test_session_model_is_per_session(client):
    s1 = client.post("/api/ai/sessions", json={"title": "甲"}).json()
    s2 = client.post("/api/ai/sessions", json={"title": "乙"}).json()
    # 库里真实存在的权重（本机装的是 qwen2.5-1.5b）
    models = [m for m in ai_local.list_models() if not m.get("vision")]
    if not models:
        pytest.skip("本机没有可用的 GGUF 权重")
    name = models[0]["name"]

    r = client.patch(f"/api/ai/sessions/{s1['id']}/model", json={"model": name})
    assert r.status_code == 200 and r.json()["session"]["model"] == name
    assert r.json()["model_state"]["exists"] is True

    other = client.get(f"/api/ai/sessions/{s2['id']}").json()
    assert (other["session"]["model"] or "") != name, "改一条会话的模型不该影响另一条"

    # 传空串 = 跟随全局默认
    client.patch(f"/api/ai/sessions/{s1['id']}/model", json={"model": ""})
    with get_conn() as conn:
        row = conn.execute("SELECT model FROM ai_sessions WHERE id=?", (s1["id"],)).fetchone()
    assert not (row["model"] or "")


def test_unknown_model_is_rejected(client):
    s = client.post("/api/ai/sessions", json={}).json()
    r = client.patch(f"/api/ai/sessions/{s['id']}/model", json={"model": "no-such-model.gguf"})
    assert r.status_code == 404 and "model_not_found" in r.text


def test_session_model_is_passed_to_the_runner(client, monkeypatch):
    """界面选了 A，推理层就必须拿到 A —— 这是「会话级模型」唯一的硬证据。"""
    models = [m for m in ai_local.list_models() if not m.get("vision")]
    if not models:
        pytest.skip("本机没有可用的 GGUF 权重")
    name = models[0]["name"]
    s = client.post("/api/ai/sessions", json={"model": name}).json()

    seen = {}

    def fake_stream(msgs, max_tokens=192, temperature=0.3, model=""):
        seen["model"] = model
        yield "好"

    monkeypatch.setattr(ai_local, "chat_stream", fake_stream)
    monkeypatch.setattr(ai_local, "current_model_name", lambda: name)
    evs = list(ai_copilot.respond_events(s["id"], "工作台里有什么", deep=True))
    done = evs[-1]["reply"]
    assert seen["model"] == name
    assert done["meta"]["model"] == name and done["meta"]["model_want"] == name
    assert "好" in done["content"]


def test_runner_reloads_only_when_model_differs(monkeypatch):
    """同一份权重连续调用不能反复重载；换了才放掉旧的。"""
    fake = object()
    ai_local._runner.llm = fake
    ai_local._runner.model = {"path": "/m/a.gguf", "name": "a.gguf"}
    monkeypatch.setattr(ai_local, "resolve_model", lambda n: {"path": "/m/a.gguf", "name": "a.gguf"})
    assert ai_local._runner.ensure("a.gguf") is fake, "同名模型不该触发重载"

    # 换模型：先把旧的放掉；这里把引擎关掉，免得真去加载几百 MB
    monkeypatch.setattr(ai_local, "resolve_model", lambda n: {"path": "/m/b.gguf", "name": "b.gguf"})
    monkeypatch.setattr(ai_local, "_enabled", lambda: False)
    assert ai_local._runner.ensure("b.gguf") is None
    assert ai_local._runner.llm is None and ai_local._runner.model is None


def test_model_state_reports_reality(client):
    st = client.get("/api/ai/runtime").json()
    assert "model" in st and "loaded" in st
    assert ai_local.model_state("no-such.gguf")["exists"] is False
