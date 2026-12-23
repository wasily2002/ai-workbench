"""R80：离线段向量索引的守卫测试。

用假的 embed（确定性哈希向量）跑，不依赖本机 1.5B 模型，也不碰真实索引文件：
- 索引与模型绑定：换模型即视为不可用，绝不混用两套向量；
- 增量：同文本不重复编码；
- 检索：一次查询 + 一次矩阵乘，返回「对比度」而不是裸余弦；
- doc_lookup 合流：语义路只在词形没把握时才补位，且不能把域外问题放进来。
"""

import importlib
import os

import pytest

cg = importlib.import_module("app.cognition")


def _fake_vec(text: str, dim: int = 32) -> list[float]:
    """确定性、且对「同义改写」有一定鲁棒的结构：按字符二元组哈希累加。"""
    v = [0.0] * dim
    s = "".join(ch for ch in text if not ch.isspace())
    for i in range(len(s) - 1):
        h = hash(s[i:i + 2]) % dim
        v[h] += 1.0
    if not any(v):
        v[0] = 1.0
    return v


@pytest.fixture()
def sem(tmp_path, monkeypatch):
    monkeypatch.setenv("COGNITION_SEM_DB", str(tmp_path / "sem.db"))
    monkeypatch.setenv("COGNITION_SEM", "auto")
    from app import sem_index
    importlib.reload(sem_index)
    monkeypatch.setattr(sem_index, "model_tag", lambda: "fake-encoder")
    monkeypatch.setattr(sem_index, "_CACHE", {"key": None, "mat": None, "rows": None})

    class _FakeEmbed:
        calls = 0

        @staticmethod
        def embed_available():
            return True

        @staticmethod
        def embed(texts):
            _FakeEmbed.calls += 1
            return [_fake_vec(t) for t in texts]

    import app.ai_local as ai_local
    monkeypatch.setattr(ai_local, "embed", _FakeEmbed.embed)
    monkeypatch.setattr(ai_local, "embed_available", _FakeEmbed.embed_available)

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text(
        "# 签到\n\n工作台积分条就是签到入口，点开弹出今日签到卡。\n\n"
        "# 报价\n\n报价页默认只显示上传入口，解析成功后再展示报价明细。\n", encoding="utf-8")
    monkeypatch.setenv("COGNITION_DOC_ROOTS", str(docs))
    cg._DOC_INDEX.update(key=None, sections=[], idf={}, idf_hi=0.0)
    yield sem_index
    cg._DOC_INDEX.update(key=None, sections=[], idf={}, idf_hi=0.0)


def test_build_is_incremental(sem, tmp_path):
    r1 = sem.build(batch=2, log=lambda *_: None)
    assert r1["ok"] and r1["encoded"] > 0
    rows1 = sem.stats()["rows"]
    r2 = sem.build(batch=2, log=lambda *_: None)
    assert r2["encoded"] == 0 and r2["skipped"] == rows1, "同文本不应重复编码"


def test_index_is_model_bound(sem, monkeypatch):
    sem.build(batch=2, log=lambda *_: None)
    assert sem.stats()["ready"] is True
    monkeypatch.setattr(sem, "model_tag", lambda: "another-encoder")
    assert sem.stats()["ready"] is False, "换模型后旧索引必须判为不可用"
    monkeypatch.setenv("COGNITION_SEM", "auto")
    assert sem.enabled() is False


def test_search_returns_contrast_not_raw_cosine(sem):
    sem.build(batch=2, log=lambda *_: None)
    out = sem.search("签到入口在哪", k=3)
    assert out["hits"], "必须能检索到东西"
    top = out["hits"][0]
    assert set(top) >= {"path", "text", "cos", "contrast"}
    assert out["median"] <= 1.0
    assert isinstance(out["query_ms"], int)


def test_doc_lookup_semantic_only_fills_gaps(sem, monkeypatch):
    sem.build(batch=2, log=lambda *_: None)
    monkeypatch.setenv("COGNITION_SEM", "1")
    # 词形能命中的问题，via 必须仍是 lexical（语义不许覆盖高置信的词形结论）
    hits = cg.doc_lookup("报价页默认显示什么", k=1)
    assert hits and hits[0]["via"] == "lexical"


def test_semantic_candidate_must_pass_lexical_ruler(sem, monkeypatch):
    """R80 实测逼出来的分工：语义只出候选，进结论必须过词形那把尺。"""
    sem.build(batch=2, log=lambda *_: None)
    monkeypatch.setenv("COGNITION_SEM", "1")

    class _Far:
        # 返回一个「对比度很高」但正文与问句毫无字面重叠的候选
        @staticmethod
        def search(text, k=5):
            return {"hits": [{"path": "far.md", "text": "山区信号弱，请提前下载离线地图。",
                              "cos": 0.98, "contrast": 0.95}],
                    "median": 0.8, "p95": 0.95, "query_ms": 1, "total_ms": 2, "rows": 3}

    monkeypatch.setattr(sem, "search", _Far.search)
    assert cg.doc_lookup("明天要不要带伞", k=1) == [], "语义候选没过词形尺，不得进结论"


def test_sem_layer_is_off_by_default(monkeypatch):
    """默认不启用（R80 实测无净增益），必须显式 COGNITION_SEM=1 才走。"""
    monkeypatch.delenv("COGNITION_SEM", raising=False)
    assert cg._sem_ready() is False


def test_doc_lookup_survives_broken_index(sem, monkeypatch):
    sem.build(batch=2, log=lambda *_: None)

    def boom(*_a, **_k):
        raise RuntimeError("index broken")

    monkeypatch.setattr(sem, "search", boom)
    monkeypatch.setenv("COGNITION_SEM", "1")
    hits = cg.doc_lookup("报价页默认显示什么", k=1)
    assert hits, "语义索引坏了也必须退回词形，不能整条检索失败"


def test_negatives_stay_empty_with_sem_on(sem, monkeypatch):
    sem.build(batch=2, log=lambda *_: None)
    monkeypatch.setenv("COGNITION_SEM", "1")
    assert cg.doc_lookup("量子色动力学的渐近自由怎么证明", k=1) == []
