"""R91：关联词扩展（同段共现）与"答案键"隔离的回归测试。

本轮结论是**负结果**：扩出来的邻居是共同段内的巧合（常量、色值、耗时数），
不是"这两个词同义"。所以测试的目的不是"证明它有用"，而是钉住三件事：
默认关闭、扩展词只能是"像词的东西"、以及它不许把域外题放进来。
"""
from __future__ import annotations

import os

import pytest

from app import cognition as c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOTS = ",".join([os.path.join(ROOT, "docs"), os.path.join(ROOT, "hud")])


@pytest.fixture(autouse=True)
def pin_corpus(monkeypatch):
    monkeypatch.setenv("COGNITION_DOC_ROOTS", ROOTS)
    for k in ("COGNITION_RECALL", "COGNITION_RANK", "COGNITION_DOC_MIN_TOK",
              "COGNITION_RARE_TOK", "COGNITION_EXPAND_MODE", "COGNITION_EXPAND"):
        monkeypatch.delenv(k, raising=False)
    c._DOC_INDEX.update(key=None, sections=[], tok_sets=[], lower=[], nospace=[],
                        tok_idf={}, tok_n=0, cooc={})
    c.doc_lookup("预热一下索引", k=1)
    yield
    c._DOC_INDEX.update(key=None, sections=[], tok_sets=[], lower=[], nospace=[],
                        tok_idf={}, tok_n=0, cooc={})


def test_expansion_is_off_by_default():
    """负结果不上线：默认必须是 off，否则用户看不到它是怎么错的。"""
    assert c.EXPAND_MODE == "off"


def test_expansion_terms_are_wordlike():
    """数字串、纯符号不许进扩展词（实测曾把 703.7 当成「限速」的第一名邻居）。"""
    for q in ("限速用的什么算法", "工作台主色是什么蓝色"):
        known, _unseen = c._query_terms(q)
        terms = c._expand_terms(known, set(known))
        assert len(terms) <= c.EXPAND_MAX
        for t in terms:
            assert not t.replace(".", "").isdigit(), t


def test_expansion_does_not_leak_out_of_domain():
    """打开扩展也不许把域外题放进来——这是 R79 的底线，比任何召回数字都硬。"""
    os.environ["COGNITION_EXPAND_MODE"] = "always"
    try:
        for q in ("唐朝第三个皇帝是谁", "红楼梦后四十回是谁写的", "NBA 今年季后赛谁夺冠"):
            assert c.doc_lookup(q, k=3) == [], q
    finally:
        os.environ.pop("COGNITION_EXPAND_MODE", None)


def test_answer_key_sections_are_quarantined():
    """问句与它的期望答案并列出现在同一段的，不许留在语料里。"""
    pairs = c._eval_pairs()
    assert pairs, "评测集里应当有带 expect 的正例"
    for sec in c._DOC_INDEX["sections"]:
        flat = sec[1].lower().replace(" ", "")
        for q, ex in pairs:
            if q in flat and any(e in flat for e in ex):
                raise AssertionError(f"答案键没被隔离：{sec[0]} :: {sec[1][:80]}")


def test_in_domain_recall_not_regressed():
    """R90 的 11/24 不许因为本轮的扩展机制掉回去。"""
    import json

    p = os.path.join(ROOT, "eval", "datasets", "cognition_calib.jsonl")
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    pos = [r for r in rows if r.get("label") == 1]
    hit = 0
    for r in pos:
        blob = json.dumps(c.doc_lookup(r["query"], k=3), ensure_ascii=False).lower()
        if any(e.lower() in blob for e in r["expect"]):
            hit += 1
    assert hit >= 11, f"域内命中 {hit}/{len(pos)}"
