"""R23：AI 副驾 —— 技能、规划、回答、会话、本机模型降级。

这些用例的重点不是「接口 200」，而是三件容易做假的事：
1) 工具真的执行了（不是把用户的话复述一遍）；
2) 规划可测（同一句话永远得到同一组工具调用）；
3) 本机模型不可用时**明确降级**，而不是假装答过。
"""

from app import ai_copilot


def test_skills_catalog(client):
    r = client.get("/api/ai/skills").json()
    names = {s["name"] for s in r["skills"]}
    assert {"workspace.overview", "files.search", "world.locate", "compute.stats",
            "compute.publish", "compute.board"} <= names
    assert all(s["desc"] for s in r["skills"])


def test_plan_is_deterministic_and_typed(client):
    assert [c["tool"] for c in ai_copilot.plan("工作台里有什么")] == ["workspace.overview"]
    assert [c["tool"] for c in ai_copilot.plan("看看算力积分")] == ["compute.stats"]
    assert [c["tool"] for c in ai_copilot.plan("任务板还有几块")] == ["compute.board"]
    calls = ai_copilot.plan("定位 22.5431 114.0579")
    assert calls[0]["tool"] == "world.locate" and calls[0]["args"]["lat"] == 22.5431
    # 同一句话两次规划必须一致（规则式，不吃随机）
    assert ai_copilot.plan("找 报价") == ai_copilot.plan("找 报价")
    # 没有命中任何技能时返回空，交给「能力清单」回答
    assert ai_copilot.plan("你好") == []


def test_message_runs_real_tool_and_persists(client):
    s = client.post("/api/ai/sessions", json={}).json()
    r = client.post(f"/api/ai/sessions/{s['id']}/messages", json={"text": "工作台里有什么"}).json()
    reply = r["reply"]
    assert reply["role"] == "assistant" and reply["content"]
    tools = reply["meta"]["tools"]
    assert tools and tools[0]["tool"] == "workspace.overview"
    assert tools[0]["ok"] is True and tools[0]["elapsed_ms"] >= 0
    # 工具卡带真实数字（文件数是查库得到的，不是模板常量）
    card = tools[0]["card"]
    assert card["type"] == "kv" and any(i["k"] == "文件" for i in card["items"])
    assert "个文件" in reply["content"]

    detail = client.get(f"/api/ai/sessions/{s['id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["actions"] and detail["actions"][0]["tool"] == "workspace.overview"
    # 首条消息自动成为会话标题
    assert detail["session"]["title"] == "工作台里有什么"


def test_publish_skill_has_side_effect_and_is_recorded(client):
    s = client.post("/api/ai/sessions", json={}).json()
    # 写库动作要显式确认（R24）：不带 confirm 只返回 needs_confirm
    pending = client.post(f"/api/ai/sessions/{s['id']}/messages",
                          json={"text": "发布一块高程瓦片 1200 2400"}).json()
    assert pending["reply"]["meta"]["needs_confirm"] is True
    r = client.post(f"/api/ai/sessions/{s['id']}/messages",
                    json={"text": "发布一块高程瓦片 1200 2400", "confirm": True}).json()
    tool = r["reply"]["meta"]["tools"][0]
    assert tool["tool"] == "compute.publish" and tool["ok"] is True
    assert "已发布任务单" in tool["text"]
    board = client.get("/api/compute/outsource/board?limit=100").json()
    assert any(t["spec"]["cx"] == 1200.0 and t["spec"]["cz"] == 2400.0 for t in board["tasks"])


def test_deep_mode_degrades_cleanly_without_model(client, monkeypatch):
    monkeypatch.setenv("AI_LOCAL_ENABLED", "0")
    s = client.post("/api/ai/sessions", json={}).json()
    r = client.post(f"/api/ai/sessions/{s['id']}/messages",
                    json={"text": "算力积分怎么样", "deep": True}).json()
    meta = r["reply"]["meta"]
    assert meta["deep"] is True and meta["degraded"] is True
    assert meta["llm_error"]                       # 明确说明为什么降级
    assert r["reply"]["content"]                   # 仍然给出基于工具结果的回答
    assert meta["tools"][0]["tool"] == "compute.stats"


def test_runtime_status_shape(client):
    st = client.get("/api/ai/runtime").json()
    assert {"enabled", "runtime", "model", "dirs", "loaded", "calls"} <= set(st)
    assert isinstance(st["dirs"], list) and st["dirs"]
