"""R45：负样本参与路由降权。

以前 👎 只写进 evolve_samples 当统计数字，路由照旧把同一句话导到同一个错技能。
现在每条候选工具都要先减掉「这句话有多像它以前答错的那句」。

测试里不碰嵌入模型（EVOLVE_EMBED=0）：直接喂字面索引，验的是扣分这条逻辑。
"""
import uuid

from app import evolve


def _index(text: str, *tools: str) -> list[dict]:
    return [{"id": i + 1, "text": text, "tool": t, "args": {}, "weight": 1,
             "source": "run", "vec": []} for i, t in enumerate(tools)]


def test_negative_sample_pulls_score_down(client):
    key = uuid.uuid4().hex[:6]
    text = f"看看算力账本第{key}次"
    idx = _index(text, "compute.ledger")
    before = evolve.hybrid_rank(text, vec=[0.0], index=idx)[0]
    assert before["penalty"] == 0 and before["neg"] is None

    evolve.capture(text, "compute.ledger", {}, ok=False, source="feedback")
    after = evolve.hybrid_rank(text, vec=[0.0], index=idx)[0]
    assert after["penalty"] > 0
    assert after["score"] < before["score"]
    assert after["neg"] == text
    # 有嵌入时是 vector-neg，纯字面时是 fuzzy-neg —— 两者都表示「扣过分」
    assert after["how"].endswith("-neg")


def test_penalty_only_hits_the_named_tool(client):
    key = uuid.uuid4().hex[:6]
    text = f"看看算力账本第{key}次"
    idx = _index(text, "compute.ledger", "compute.stats")
    evolve.capture(text, "compute.ledger", {}, ok=False, source="feedback")
    by_tool = {r["tool"]: r for r in evolve.hybrid_rank(text, vec=[0.0], index=idx)}
    assert by_tool["compute.ledger"]["penalty"] > 0
    assert by_tool["compute.stats"]["penalty"] == 0
    assert by_tool["compute.stats"]["score"] > by_tool["compute.ledger"]["score"]
    # 排序真的翻过来了：错过的那个工具不再排第一
    assert evolve.hybrid_rank(text, vec=[0.0], index=idx)[0]["tool"] == "compute.stats"


def test_unrelated_text_gets_no_penalty(client):
    tool = f"files.search.{uuid.uuid4().hex[:6]}"      # 独立技能名，免得被别的用例串味
    evolve.capture("把仓库里所有图纸列出来", tool, {}, ok=False, source="feedback")
    pen, neg = evolve.negative_penalty("今天星期几", tool)
    assert pen == 0.0 and neg is None


def test_negative_index_refreshes_after_new_feedback(client):
    key = uuid.uuid4().hex[:6]
    text = f"工位{key}在哪个房间"
    evolve.negative_index()
    evolve.capture(text, "bench.pin", {}, ok=False, source="feedback")
    negs = evolve.negative_index()
    assert any(t == text for t, _bg, _w in (negs.get("bench.pin") or []))
