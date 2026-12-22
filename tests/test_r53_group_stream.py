"""R53：群聊流式（SSE）与「确认执行」。

流式不是把一次性结果切碎发：它必须让群里看得到「计划 → 工具 → 逐字 → 待确认」，
而且待确认那一步**不许自己动手**——群里一句 `@AI 跑个测试` 不该在没人点头时就把机器占了。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, group_chat
from app.db import get_conn


def _last_ai(gid, mid):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM group_messages WHERE group_id=? AND member_id=? AND role='ai'"
                            " ORDER BY id DESC LIMIT 1", (gid, mid)).fetchone()


def _ai_of(g):
    return next(m for m in g["members"] if m["kind"] == "ai")


def test_stream_emits_plan_tool_msg(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "流式群"}).json()
    gid, ai = g["group"]["id"], _ai_of(g)

    def fake_events(sid, message, deep=False, confirm=False, route_text=None):
        yield {"type": "plan", "calls": [{"tool": "git.status", "args": {}}], "source": "rule"}
        yield {"type": "tool", "tool": "git.status", "ok": True, "ms": 3, "text": "干净", "card": None}
        yield {"type": "delta", "text": "仓库"}
        yield {"type": "delta", "text": "干净"}
        yield {"type": "done", "reply": {"content": "仓库干净", "meta": {"tools": []}}}

    monkeypatch.setattr(ai_copilot, "respond_events", fake_events)
    events = list(group_chat.post_stream(gid, f"@{ai['name']} 仓库现在什么状态"))
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["human", "start"] and kinds[-1] == "done"
    assert "delta" in kinds and "msg" in kinds
    msg = next(e for e in events if e["type"] == "msg")
    assert msg["content"] == "仓库干净"
    assert _last_ai(gid, ai["id"])["content"] == "仓库干净", "流结束后必须真落库，刷新页面还在"


def test_stream_pending_requires_confirm(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "确认群"}).json()
    gid, ai = g["group"]["id"], _ai_of(g)
    ran = {}

    def fake_events(sid, message, deep=False, confirm=False, route_text=None):
        ran["confirm"] = confirm
        if not confirm:
            yield {"type": "pending", "calls": [{"tool": "shell.run", "args": {"cmd": "pytest -q"}}],
                   "confirm_token": "t1"}
            yield {"type": "done", "reply": {"content": "这一步会写库（shell.run），确认后我才执行。",
                                            "meta": {"needs_confirm": True}}}
        else:
            yield {"type": "tool", "tool": "shell.run", "ok": True, "ms": 900, "text": "ok", "card": None}
            yield {"type": "done", "reply": {"content": "跑完了", "meta": {}}}

    monkeypatch.setattr(ai_copilot, "respond_events", fake_events)
    events = list(group_chat.post_stream(gid, f"@{ai['name']} 跑一下测试"))
    assert any(e["type"] == "pending" for e in events)
    assert ran["confirm"] is False, "第一轮不许带 confirm 动手"

    r = group_chat.confirm_member(gid, ai["id"])
    assert ran["confirm"] is True
    assert r["message"]["content"] == "跑完了"


def test_confirm_refused_when_nothing_pending(client):
    g = client.post("/api/group/groups", json={"name": "空确认群"}).json()
    gid, ai = g["group"]["id"], _ai_of(g)
    with get_conn() as conn:
        conn.execute("INSERT INTO group_messages(group_id, member_id, role, content, meta_json)"
                     " VALUES (?,?,?,?,?)", (gid, ai["id"], "ai", "仓库干净", "{}"))
        conn.commit()
    with pytest.raises(group_chat.GroupError) as e:
        group_chat.confirm_member(gid, ai["id"])
    assert e.value.code == "nothing_pending"


def test_stream_api_sets_sse_headers(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "SSE 群"}).json()
    gid, ai = g["group"]["id"], _ai_of(g)
    monkeypatch.setattr(ai_copilot, "respond_events",
                        lambda *a, **k: iter([{"type": "done", "reply": {"content": "嗯", "meta": {}}}]))
    with client.stream("POST", f"/api/group/groups/{gid}/stream",
                       json={"text": f"@{ai['name']} 在吗"}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    assert '"type": "human"' in body and "[DONE]" in body


def test_stream_rejects_empty_text(client):
    g = client.post("/api/group/groups", json={"name": "空话群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/stream", json={"text": "   "})
    assert r.status_code == 400
