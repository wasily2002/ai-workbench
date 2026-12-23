"""R94：群聊里「答非所问」与「四条一模一样」两件事。

用户贴的那张截图：他在群里 @所有人 问「现在用向量数据库 + CNN 太占内存、效率低，
有没有更像人类的思考方式」，四个 AI 成员回了**同一段写死的能力清单**，里面还带着
「找 报价」这种与问题无关的业务例子；其中一个成员还重复贴了两条。

根因两处，这里逐条钉住：
1. `ai_copilot._template_answer` 在没有命中任何技能时，返回的是一段**完全不看问题**的
   自我介绍。现在分三档：问能力 → 列能力（名字取自 SKILLS，不写死业务词）；
   文档里有出处 → 摘原文；都没有 → 明说答不了并复述问题。
2. 群聊一轮里多个成员共享同一个兜底分支，于是内容完全相同。现在同一轮按内容去重，
   后来者整条不发（不是发一句「同上」占版面）。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, group_chat


# ---------------- 兜底回答不再念能力清单 ----------------

def test_no_tool_answer_never_dumps_hardcoded_menu():
    """开放性问题（没有任何技能命中）不许回能力清单，尤其不许出现写死的业务例子。"""
    q = "现在的方式太占用内存、效率低，有没有更好的方式实现和人类一样的思考"
    assert ai_copilot.plan_any(q)[0] == [], "这条问题本来就不该命中技能"
    ans = ai_copilot._template_answer(q, [])
    assert "找 报价" not in ans, "能力清单里的例子必须来自 SKILLS，不能写死某个业务词"
    assert "我可以直接操作这个工作台" not in ans, "没被问「你能干什么」时不该自我介绍"
    # 要么给出带出处的摘录，要么明确说答不了——不能装作答了
    assert ("没法直接回答" in ans) or ("文档" in ans)


def test_no_tool_answer_does_not_echo_the_question():
    """不复述原话：抄问题会污染群聊全文检索（R60 一条需求命中两遍），群里原消息本来就在。"""
    q = "量子纠缠能不能用来做星际通信"
    ans = ai_copilot._no_tool_answer(q)
    assert "量子纠缠" not in ans


def test_capability_question_gets_live_skill_list():
    ans = ai_copilot._no_tool_answer("你能做什么")
    assert "我能直接操作这个工作台" in ans
    assert any(s["name"] in ans for s in ai_copilot.SKILLS.values()), "清单要来自 SKILLS"


def test_capability_list_has_no_stale_business_word():
    """SKILLS 里没有的业务词，绝不能出现在兜底回答里（截图里那句就是这种）。"""
    ans = ai_copilot._no_tool_answer("你会什么")
    for token in ("报价", "图纸", "高程"):
        assert token not in ans, f"「{token}」不是技能名，不该出现在能力清单里"


def test_message_echo_strips_system_prompt():
    """万一调用方把整段群提示当 message 传进来，回答里不许出现系统话术。"""
    prompt = ("（这是工作台的群聊。你在群里的名字是「图纸小哥」。只有被 @ 到时才开口…）\n"
              "群聊最近几条：\n- 我: 早\n\n现在被点名的问题是：量子纠缠能不能用来做星际通信")
    ans = ai_copilot._no_tool_answer(prompt)
    assert "图纸小哥" not in ans, "回答里不许出现系统话术"
    assert "群聊最近几条" not in ans
    # 问题是当问题对待的（给线索或明说答不了），而不是被当成长篇系统提示的一部分
    assert ("文档" in ans) or ("没法直接回答" in ans)


def test_loose_doc_hits_finds_something_with_out_of_vocab_words(monkeypatch):
    """原话里夹着 CNN／向量数据库这类语料外词时，严格检索会全空，弱匹配要能给出线索。"""
    from pathlib import Path
    from app import cognition
    docs = Path(__file__).resolve().parents[1] / "docs"
    if not docs.is_dir():
        pytest.skip("仓库里没有 docs/")
    monkeypatch.setenv("COGNITION_DOC_ROOTS", str(docs))
    # 让缓存失效而不是 clear()：_corpus() 直接读 _DOC_INDEX["key"]，清空会 KeyError，
    # 而 _loose_doc_hits 的 except 会把异常吞成"没找到"——测试就会静默变成假失败。
    cognition._DOC_INDEX["key"] = None
    cognition._DOC_INDEX["sections"] = []
    hits = ai_copilot._loose_doc_hits(
        "现在用向量数据库 CNN 太占用内存 效率低 有没有更好的方式实现和人类一样的思考", k=2)
    assert hits, "关联段落应当能被捞出来（允许低分，但要有）"
    assert all(0.15 <= h["score"] <= 1.0 for h in hits)
    assert all(h["title"] and h["snippet"] for h in hits)


# ---------------- 群聊同轮去重 ----------------

def test_at_all_with_open_question_speaks_once(client):
    """用户截图里的场景：@所有人 问一个开放问题，不许刷出四条一样的话。"""
    g = client.post("/api/group/groups", json={"name": "R94 讨论群"}).json()
    gid = g["group"]["id"]
    client.post(f"/api/group/groups/{gid}/members", json={"name": "算法专家", "kind": "ai"})
    client.post(f"/api/group/groups/{gid}/members", json={"name": "图纸核对", "kind": "ai"})
    q = ("@所有人 现在用向量数据库+CNN 太占用内存、效率也低，"
         "有没有更好的方式实现和人类一样的思考和执行能力")
    r = client.post(f"/api/group/groups/{gid}/messages", json={"text": q}).json()
    assert len(group_chat.mentions(q, group_chat._ai_members(gid))) == 3, "三个 AI 都被叫到"
    assert len(r["replies"]) == 1, "同一段内容只说一次"
    text = r["replies"][0]["content"]
    assert "找 报价" not in text
    assert ("你问的是" in text) or ("文档" in text), "回答要针对问题，不能是自我介绍"


def test_duplicate_content_is_dropped_not_echoed(client):
    """去重是「不发」，不是「发一句同上」——群里不该出现占位句。"""
    g = client.post("/api/group/groups", json={"name": "R94 去重群"}).json()
    gid = g["group"]["id"]
    client.post(f"/api/group/groups/{gid}/members", json={"name": "甲", "kind": "ai"})
    r = client.post(f"/api/group/groups/{gid}/messages", json={"text": "@所有人 现在几点"}).json()
    for rep in r["replies"]:
        assert "同上" not in rep["content"]
