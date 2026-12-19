"""P1-4：AI 输出必须带标识与引用结构。"""
from app.ask import ask


def test_answer_carries_ai_label():
    r = ask("完全不存在的关键词 abcdefg")
    assert r["ai_generated"] is True
    assert r["ai_label"]
    assert isinstance(r["sources"], list)
    assert r["model"]
