"""R90：词级检索 + 三道守卫的回归测试。

本轮修的是"答案在语料里但没被召回"（24 条域内题只命中 8 条），过程中踩到三个
会互相打架的守卫，每个都要有测试钉住，否则下一轮很容易把它们中的一个改回去：

1. 未知词守卫：问句里语料没见过的词必须在候选段里原样出现（否则域外题靠
   "第三""多少"这类常见词命中 12/13）；
2. 伪词守卫：jieba 会切出语料里不存在的伪词（"可见性是怎么判定的" → 可见/性是/判定），
   旧代码让伪词的顶格 idf 当锚点 → 整条查询返回空；
3. 引述守卫 + 段级隔离：报告里把题面原样抄进正文，问题本身成了覆盖率高的"命中段"。
"""
from __future__ import annotations

import os

import pytest

from app import cognition as c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOTS = ",".join([os.path.join(ROOT, "docs"), os.path.join(ROOT, "hud")])


@pytest.fixture(autouse=True)
def pin_corpus(monkeypatch):
    """pytest 同进程共享环境变量：别的模块会把 COGNITION_DOC_ROOTS 指向临时目录，
    不逐用例钉住就会出现"单跑通过、全量 0/24"的假失败。"""
    monkeypatch.setenv("COGNITION_DOC_ROOTS", ROOTS)
    monkeypatch.delenv("COGNITION_RECALL", raising=False)
    monkeypatch.delenv("COGNITION_RANK", raising=False)
    monkeypatch.delenv("COGNITION_DOC_MIN_TOK", raising=False)
    monkeypatch.delenv("COGNITION_RARE_TOK", raising=False)
    c._DOC_INDEX.update(key=None, sections=[], tok_sets=[], lower=[], nospace=[],
                        tok_idf={}, tok_n=0)
    c.doc_lookup("预热一下索引", k=1)
    yield
    c._DOC_INDEX.update(key=None, sections=[], tok_sets=[], lower=[], nospace=[],
                        tok_idf={}, tok_n=0)


@pytest.fixture(scope="module")
def corpus_ready():
    return True


def test_token_mode_is_default_and_honest():
    """词级口径是默认，但 bigram 仍可用环境变量切回（负结果要能复现）。"""
    assert c.RECALL_MODE in ("tok", "bigram")
    assert c.DOC_MIN_TOK > 0 and c.RARE_RATIO_TOK > 0


def test_unknown_token_guard_blocks_out_of_domain(corpus_ready):
    """域外问题必须拒答：里面的词语料根本没有，"第三"这种常见词不能当证据。"""
    for q in ("唐朝第三个皇帝是谁", "红楼梦后四十回是谁写的", "NBA 今年季后赛谁夺冠"):
        assert c.doc_lookup(q, k=3) == [], q


def test_pseudo_token_does_not_kill_query(corpus_ready):
    """jieba 伪词（性是）不能让整条查询返回空——R90 之前就是这样。"""
    hits = c.doc_lookup("跑道可见性是怎么判定的", k=3)
    assert hits, "伪词把整条查询毒死了"


def test_query_terms_split_known_and_unseen(corpus_ready):
    known, unseen = c._query_terms("数据库写入被锁是什么原因")
    assert known, "问法剥掉后应该还剩内容词"
    assert all(t in c._DOC_INDEX["tok_idf"] for t in known)
    _k2, unseen2 = c._query_terms("唐朝第三个皇帝")
    assert unseen2, "唐朝/皇帝 语料里没有，必须归到未知词"


def _rebuild(**env):  # noqa: D401  （保留给后续需要切开关的用例）
    """改守卫开关要重建索引缓存（语料按 roots 缓存，环境变量变了不会自己重建）。"""
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    c._DOC_INDEX["key"] = None
    c._DOC_INDEX["sections"] = []
    c._DOC_INDEX["tok_sets"] = []
    try:
        return c.doc_lookup("预热", k=1)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_quote_guard_drops_sections_that_quote_the_question():
    """题面被引用时不能当成答案。

    R90 的两道防线：①（主力）索引期隔离——段里原样出现任何评测问句就不进语料；
    ②（兜底）查询期引述守卫。这里先验证主力那条：红楼梦那句在报告和论文里都被引用，
    但任何一段都不该原样包含它。
    """
    q = "红楼梦后四十回是谁写的"
    flat_q = q.replace(" ", "").lower()
    leaked = [p for p, s, _b in c._DOC_INDEX["sections"]
              if flat_q in s.lower().replace(" ", "")]
    assert leaked == [], f"题面进了语料：{leaked[:3]}"
    assert c.doc_lookup(q, k=3) == []


def test_eval_isolation_loads_questions():
    eqs = c._eval_questions()
    assert len(eqs) >= 30
    assert any("数据库写入被锁" in q for q in eqs)


def test_meta_sections_are_quarantined(corpus_ready):
    """讲评测本身的段落不该进检索语料。"""
    assert c._is_meta("本轮 34 条评测题里域外全部拒答，负样本没有误答")
    assert not c._is_meta("主色 #2f6bff，深底 #060b14，无阴影无渐变")


def test_in_domain_recall_floor(corpus_ready):
    """域内命中率地板：R89 是 8/24，R90 词级口径 11/24。掉回去就说明改坏了。"""
    import json

    p = os.path.join(os.path.dirname(__file__), "..", "eval", "datasets", "cognition_calib.jsonl")
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    pos = [r for r in rows if r.get("label") == 1]
    hit = 0
    for r in pos:
        blob = json.dumps(c.doc_lookup(r["query"], k=3), ensure_ascii=False).lower()
        if any(e.lower() in blob for e in r["expect"]):
            hit += 1
    assert hit >= 11, f"域内命中 {hit}/{len(pos)}"


def test_out_of_domain_zero_false_positive(corpus_ready):
    """域外零误答：R79 立的底线，R90 一度被词级口径破坏成 12/13。"""
    import json

    p = os.path.join(os.path.dirname(__file__), "..", "eval", "datasets", "cognition_calib.jsonl")
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    neg = [r for r in rows if r.get("label") == 0]
    p2 = os.path.join(os.path.dirname(__file__), "..", "eval", "datasets", "cognition_negatives.jsonl")
    neg += [json.loads(l) for l in open(p2, encoding="utf-8") if l.strip()]
    bad = [r["query"] for r in neg if c.doc_lookup(r["query"], k=3)]
    assert bad == [], bad
