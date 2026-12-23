"""R79：评测集与知识库互斥 + 未登录词 IDF 口径守卫。

这一轮的根因是一个方法论错误：把评测题面逐字写进 `docs/` 的论文和报告里，
二级检索就会把这些字当成「资料」，于是「域外问题」拿到字面重合 1.0 的命中，
测出来的不是检索能力，而是「我有没有见过这句话」。
"""

import json
import os

import pytest

from app import cognition as cg


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DS = os.path.join(ROOT, "eval", "datasets")
FILES = ("cognition_repeat.jsonl", "cognition_paraphrase.jsonl", "cognition_negatives.jsonl")


@pytest.fixture(autouse=True)
def _pin_prod_roots(monkeypatch):
    """pytest 同进程共享 os.environ：别的测试模块会改 COGNITION_DOC_ROOTS，必须每个用例重新钉住。"""
    monkeypatch.setenv("COGNITION_DOC_ROOTS", ",".join([os.path.join(ROOT, "docs"),
                                                        os.path.join(ROOT, "hud")]))
    monkeypatch.setenv("COGNITION_WEB", "0")
    cg._DOC_INDEX.update(key=None, sections=[], idf={}, idf_hi=0.0)
    yield
    cg._DOC_INDEX.update(key=None, sections=[], idf={}, idf_hi=0.0)


def _load(fn):
    p = os.path.join(DS, fn)
    assert os.path.exists(p), f"缺数据集：{p}"
    rows = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
    return rows


def test_datasets_exist_and_parse():
    ids = []
    for fn in FILES:
        rows = _load(fn)
        assert rows, f"{fn} 为空"
        for r in rows:
            assert r.get("id") and r.get("query"), f"{fn} 缺 id/query：{r}"
            ids.append(r["id"])
    assert len(ids) == len(set(ids)), "数据集 id 重复"


def test_corpus_excludes_eval_and_tests():
    secs = cg._corpus()
    assert secs, "语料为空"
    bad = [p for p, _t, _sb in secs
           if "eval" + os.sep in p or "tests" + os.sep in p or "node_modules" in p]
    assert not bad, f"评测/测试目录进了知识库：{bad[:3]}"


def test_queries_not_in_corpus():
    """核心不变量：题面不得出现在被索引的语料里。"""
    secs = cg._corpus()
    blob = "\n".join(t for _p, t, _sb in secs)
    leaked = [r["query"] for fn in FILES for r in _load(fn) if r["query"] in blob]
    assert not leaked, f"题面泄漏进语料：{leaked}"


def test_unseen_bigram_gets_max_idf():
    cg._corpus()
    hi = cg._DOC_INDEX["idf_hi"]
    idf = cg._DOC_INDEX["idf"]
    assert hi > 0
    assert hi >= max(idf.values()) - 1e-9, "未登录词必须拿到最大 idf"


def test_negative_question_returns_no_hit():
    """域外问题在净化后的语料上不应命中任何本地资料。"""
    cg._corpus()
    for r in _load("cognition_negatives.jsonl"):
        hits = cg.doc_lookup(r["query"], k=3)
        assert not hits, f"域外问题命中了本地资料：{r['id']} {hits[0]['title']}"


def test_positive_question_still_hits():
    """守卫不能把真问题一起打死。"""
    cg._corpus()
    hit = 0
    for fn in ("cognition_repeat.jsonl", "cognition_paraphrase.jsonl"):
        for r in _load(fn):
            if cg.doc_lookup(r["query"], k=3):
                hit += 1
    assert hit >= 6, f"正样本命中只剩 {hit}/16，守卫过严"


def test_log_records_real_lookup_flag(monkeypatch, tmp_path):
    """认知日志里的 looked_up 必须是「这一次真的去查了」，不能恒为 1。"""
    monkeypatch.setenv("COGNITION_WEB", "0")
    monkeypatch.setenv("COGNITION_DB", str(tmp_path / "r79-log.db"))
    q = "工作台签到入口在哪"
    cg.remember(q, "【签到】工作台积分条即签到入口，点开弹今日签到卡。", "file:///docs/x.md")
    out = cg.judge(q, save=True)
    assert out["from_memory"], "记忆里已有据，必须走快记忆直达"
    with cg._db() as c:
        row = c.execute("SELECT looked_up FROM cognition_log WHERE id=?", (out["id"],)).fetchone()
    assert row is not None
    assert row["looked_up"] == 0, "记忆直达不应被记成「查过」"
