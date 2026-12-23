# -*- coding: utf-8 -*-
"""R78：语义精排的边界条件（默认关闭、嵌入不可用时不退化、归一化正确）。

不测「语义精排效果好」——它在本机被实测否决了（见 `docs/r78-retrieval-eval.json`
与论文 §6.4）。这里只锁三件事：默认不走模型、模型不可用时不乱来、向量归一化正确。
"""
import math
import os
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.gettempdir())
os.environ.setdefault("COGNITION_DB", str(TMP / "cg-test-r78.db"))
os.environ["COGNITION_KEY"] = str(TMP / "cg-test-r78.key")
os.environ["COGNITION_WEB"] = "0"

DOCS = TMP / "cg-r78-docs"
DOCS.mkdir(exist_ok=True)
(DOCS / "height.md").write_text(
    "# 高程\n\n地面的高度只有一个真值入口 surfaceHeight(x, z)，其余都是它的别名。\n",
    encoding="utf-8")
os.environ["COGNITION_DOC_ROOTS"] = str(DOCS)

from app import cognition as cg  # noqa: E402


@pytest.fixture(autouse=True)
def _own_corpus(monkeypatch):
    """别的测试模块会改 COGNITION_DOC_ROOTS（同进程共享环境变量），这里每次重新钉住，
    并清掉按 roots 缓存的语料索引。"""
    monkeypatch.setenv("COGNITION_DOC_ROOTS", str(DOCS))
    cg._DOC_INDEX.update(key=None, sections=[])
    yield
    cg._DOC_INDEX.update(key=None, sections=[])


def test_unit_vector_is_normalised():
    v = cg._unit([3.0, 4.0])
    assert v == pytest.approx([0.6, 0.8])
    assert math.isclose(cg._cos(v, v), 1.0, rel_tol=1e-9)
    assert cg._unit([0.0, 0.0]) == [0.0, 0.0], "零向量不能炸"


def test_rerank_is_off_by_default(monkeypatch):
    monkeypatch.delenv("COGNITION_RERANK", raising=False)
    assert cg._rerank_enabled() is False, "在线默认必须走词形快路（实测 14.7 s 不可接受）"
    monkeypatch.setenv("COGNITION_RERANK", "1")
    assert cg._rerank_enabled() is True


def test_hits_are_marked_lexical_when_rerank_off(monkeypatch):
    monkeypatch.delenv("COGNITION_RERANK", raising=False)
    hits = cg.doc_lookup("地面高度只有一个真值入口吗")
    assert hits, "词形通道自己就要能查到"
    assert hits[0]["via"] == "lexical"


def test_semantic_returns_none_when_embedding_unavailable(monkeypatch):
    from app import ai_local
    monkeypatch.setattr(ai_local, "embed_available", lambda: False)
    assert cg._semantic("随便问一句", ["随便一段"]) is None


def test_rerank_on_but_embed_down_still_returns_lexical(monkeypatch):
    from app import ai_local
    monkeypatch.setenv("COGNITION_RERANK", "1")
    monkeypatch.setattr(ai_local, "embed_available", lambda: False)
    hits = cg.doc_lookup("地面高度只有一个真值入口吗")
    assert hits and hits[0]["via"] == "lexical", "模型不可用时必须退回词形，不能返回空"
