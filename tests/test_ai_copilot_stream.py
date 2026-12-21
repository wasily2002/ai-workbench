"""R24：副驾的流式回合与写库确认。

这两件事都很容易做成「看起来对」：
- 流式：不是把整段回答分几次吐出，而是**工具跑完一条就推一条**，delta 逐段到达；
- 确认：不点确认就必须**真的一点都没写库**，点了才写。
所以这里既断言事件顺序，也断言数据库状态没被偷改。
"""

import json

from app import ai_copilot
from app.db import get_conn

EVENTS = ("plan", "tool", "delta", "pending", "done")


def _count_tasks() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) n FROM compute_tasks").fetchone()["n"]


def test_stream_events_order_for_readonly_tool(client):
    s = client.post("/api/ai/sessions", json={}).json()
    with client.stream("POST", f"/api/ai/sessions/{s['id']}/stream",
                       json={"text": "工作台里有什么"}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        raw = "".join(r.iter_text())
    assert raw.rstrip().endswith("[DONE]")
    evs = [json.loads(l[6:]) for l in raw.splitlines() if l.startswith("data: ") and l[6:] != "[DONE]"]
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "plan" and kinds[-1] == "done"
    assert "tool" in kinds and kinds.index("tool") < kinds.index("done")
    tool = next(e for e in evs if e["type"] == "tool")
    assert tool["tool"] == "workspace.overview" and tool["ok"] is True
    done = evs[-1]["reply"]
    assert done["meta"]["tools"][0]["tool"] == "workspace.overview"
    assert done["id"] and done["content"]


def test_side_effect_waits_for_confirmation(client):
    before = _count_tasks()
    s = client.post("/api/ai/sessions", json={}).json()
    evs = [e for e in ai_copilot.respond_events(s["id"], "发布一块高程瓦片 300 600")]
    kinds = [e["type"] for e in evs]
    assert "pending" in kinds and "tool" not in kinds
    pending = next(e for e in evs if e["type"] == "pending")
    assert pending["calls"][0]["tool"] == "compute.publish"
    assert len(pending["confirm_token"]) == 16
    assert _count_tasks() == before, "没确认就写了库"
    assert evs[-1]["reply"]["meta"]["needs_confirm"] is True

    # 确认后才执行；同一句话再跑一次不会再问
    evs2 = [e for e in ai_copilot.respond_events(s["id"], "发布一块高程瓦片 300 600", confirm=True)]
    tool = next(e for e in evs2 if e["type"] == "tool")
    assert tool["tool"] == "compute.publish" and tool["ok"] is True
    assert _count_tasks() == before + 1


def test_confirm_token_changes_with_the_plan(client):
    s = client.post("/api/ai/sessions", json={}).json()
    a = ai_copilot.confirm_token(s["id"], ai_copilot.plan("发布一块高程瓦片 300 600"))
    b = ai_copilot.confirm_token(s["id"], ai_copilot.plan("发布一块高程瓦片 900 600"))
    c = ai_copilot.confirm_token(s["id"] + 999, ai_copilot.plan("发布一块高程瓦片 300 600"))
    assert len({a, b, c}) == 3


def test_stream_confirm_reuses_last_user_message(client):
    s = client.post("/api/ai/sessions", json={}).json()
    with client.stream("POST", f"/api/ai/sessions/{s['id']}/stream",
                       json={"text": "发布一块高程瓦片 150 150"}) as r:
        "".join(r.iter_text())
    detail = client.get(f"/api/ai/sessions/{s['id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["meta"]["needs_confirm"] is True

    with client.stream("POST", f"/api/ai/sessions/{s['id']}/stream",
                       json={"confirm": True}) as r:
        raw = "".join(r.iter_text())
    assert '"type": "tool"' in raw
    detail = client.get(f"/api/ai/sessions/{s['id']}").json()
    # 确认这一次没有再多出一条用户消息
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "assistant"]


def test_messages_endpoint_also_requires_confirm(client):
    before = _count_tasks()
    s = client.post("/api/ai/sessions", json={}).json()
    r = client.post(f"/api/ai/sessions/{s['id']}/messages",
                    json={"text": "发布一块高程瓦片 400 400"}).json()
    assert r["reply"]["meta"]["needs_confirm"] is True and _count_tasks() == before
    r2 = client.post(f"/api/ai/sessions/{s['id']}/messages",
                     json={"text": "发布一块高程瓦片 400 400", "confirm": True}).json()
    assert r2["reply"]["meta"]["tools"][0]["ok"] is True and _count_tasks() == before + 1
