"""R52：群聊里的 AI 员工。

用户给的那个视频是「把 Codex 拉进群聊，终于在聊天里用上 AI」。
功能最容易做假的地方在两点，所以这里逐条钉住：

1. **不 @ 不说话**：群里没点名，AI 一条都不许冒出来（否则就是个噪音源）；
2. **@ 了真干活**：回答不是硬编码文本，而是走了副驾那套技能（能查时间、能读文件），
   并且工具结果留在 meta 里、消息留在库里、AI 成员背后真的有会话。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, group_chat
from app.db import get_conn


def _msgs(gid):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM group_messages WHERE group_id=? ORDER BY id", (gid,)).fetchall()


def test_new_group_has_me_and_one_ai(client):
    g = client.post("/api/group/groups", json={"name": "报价群", "topic": "报价单核对"}).json()
    names = [(m["name"], m["kind"]) for m in g["members"]]
    assert ("我", "human") in names and any(k == "ai" for _, k in names)
    ai = next(m for m in g["members"] if m["kind"] == "ai")
    assert ai["session_id"], "AI 成员背后必须有会话，否则它只是个头像"


def test_silent_without_at(client):
    g = client.post("/api/group/groups", json={"name": "安静群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/messages", json={"text": "今天下午三点开个会"}).json()
    assert r["replies"] == []
    assert len(_msgs(gid)) == 1, "没人被 @，库里不该多出 AI 的话"


def test_at_ai_runs_real_tool(client):
    g = client.post("/api/group/groups", json={"name": "干活群"}).json()
    gid, ai_name = g["group"]["id"], next(m["name"] for m in g["members"] if m["kind"] == "ai")
    r = client.post(f"/api/group/groups/{gid}/messages",
                    json={"text": f"@{ai_name} 现在几点"}).json()
    assert len(r["replies"]) == 1
    rep = r["replies"][0]
    assert rep["name"] == ai_name
    tools = rep["meta"].get("tools") or []
    assert [t["tool"] for t in tools] == ["time.now"], "群里的 AI 要真的调技能，不是陪聊"
    rows = _msgs(gid)
    assert [x["role"] for x in rows] == ["human", "ai"]
    assert len(rows[1]["content"]) > 0


def test_at_all_and_substring_match(client):
    g = client.post("/api/group/groups", json={"name": "多人群"}).json()
    gid = g["group"]["id"]
    client.post(f"/api/group/groups/{gid}/members", json={"name": "报价助手", "kind": "ai"})
    # 用名字的一部分也要能喊到人（群里没人会打全名）
    r = client.post(f"/api/group/groups/{gid}/messages", json={"text": "@报价 查一下时间"}).json()
    assert [x["name"] for x in r["replies"]] == ["报价助手"]

    r2 = client.post(f"/api/group/groups/{gid}/messages", json={"text": "@所有人 报个时间"}).json()
    # R94：@所有人 的语义是「把全部 AI 成员都叫上」，这一条在**点名解析**层面断言；
    # 落库条数不能照旧钉成 2——两个成员都调 time.now 时内容是同一句，R94 起同轮去重，
    # 后来的那条整条不发（否则群里就是一串一模一样的时间）。
    ais = group_chat._ai_members(gid)
    assert len(ais) == 2
    assert len(group_chat.mentions("@所有人 报个时间", ais)) == 2, "@所有人 要把全部 AI 成员都叫上"
    contents = [x["content"] for x in r2["replies"]]
    assert contents, "总得有人回"
    assert len(contents) == len(set(contents)), "同一轮里不许出现两条一模一样的话"

def test_unknown_mention_stays_silent(client):
    g = client.post("/api/group/groups", json={"name": "陌生人"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/messages", json={"text": "@不存在的人 你好"}).json()
    assert r["replies"] == []


def test_member_model_is_switchable(client):
    from app import ai_local
    models = [m for m in ai_local.list_models() if not m.get("vision")]
    if not models:
        pytest.skip("本机没有可用的 GGUF 权重")
    name = models[0]["name"]
    g = client.post("/api/group/groups", json={"name": "换模型群"}).json()
    gid = g["group"]["id"]
    ai = next(m for m in g["members"] if m["kind"] == "ai")
    r = client.patch(f"/api/group/groups/{gid}/members/{ai['id']}/model", json={"model": name})
    assert r.status_code == 200
    assert any(m["id"] == ai["id"] and m["model"] == name for m in r.json()["members"])
    with get_conn() as conn:
        row = conn.execute("SELECT model FROM ai_sessions WHERE id=?", (ai["session_id"],)).fetchone()
    assert row["model"] == name, "会话也要跟着改，否则只是列表中看得到"

    bad = client.patch(f"/api/group/groups/{gid}/members/{ai['id']}/model", json={"model": "nope.gguf"})
    assert bad.status_code == 404


def test_delete_group_cleans_sessions(client):
    g = client.post("/api/group/groups", json={"name": "临时群"}).json()
    gid = g["group"]["id"]
    sids = [m["session_id"] for m in g["members"] if m["session_id"]]
    assert sids
    assert client.delete(f"/api/group/groups/{gid}").status_code == 200
    with get_conn() as conn:
        for sid in sids:
            assert not conn.execute("SELECT id FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    assert client.get(f"/api/group/groups/{gid}").status_code == 404


def test_mention_parser_unit():
    ais = [{"id": 1, "name": "AI 助手"}, {"id": 2, "name": "图纸小哥"}]
    assert group_chat.mentions("大家看看", ais) == []
    assert [m["id"] for m in group_chat.mentions("@图纸小哥 看下这份图", ais)] == [2]
    # @AI 只喊「AI 助手」一个人：把它当全体会让默认群的每次点名都变成全员刷屏
    assert [m["id"] for m in group_chat.mentions("@AI 现在几点", ais)] == [1]
    assert [m["id"] for m in group_chat.mentions("@所有人 报个到", ais)] == [1, 2]
    assert group_chat.mentions("这个问题 @谁 都不知道", ais) == []
