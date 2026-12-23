"""R93：降级信号统一出口（/api/selfcheck）+ 词级索引磁盘缓存。

两件事对应两类"没人会主动去看的失败"：
1. 五类降级（库/中继/模型/语料/任务）各自散在五个地方，谁都不汇总，于是坏了也没人知道；
2. 词级索引每次进程重建 ~9 s，用户第一次提问像卡住、全量测试从 6.5 min 涨到 9.4 min。
"""
import os
import time

import pytest

from app import cognition as cog
from app import selfcheck


def test_selfcheck_covers_five_probes():
    body = selfcheck.run()
    names = [i["name"] for i in body["items"]]
    assert names == ["schema", "relay", "model", "corpus", "tasks"]
    for item in body["items"]:
        assert item["level"] in ("ok", "warn", "bad")
        assert item["ok"] == (item["level"] == "ok")
        assert isinstance(item["detail"], str) and item["detail"]
    assert body["level"] in ("ok", "warn", "bad")
    assert body["ok"] == (body["level"] == "ok")
    assert set(body["degraded"]) <= set(names)


def test_selfcheck_worst_level_wins(monkeypatch):
    monkeypatch.setattr(selfcheck, "PROBES", (
        lambda: selfcheck._item("a", "A", "ok", "fine"),
        lambda: selfcheck._item("b", "B", "warn", "meh"),
        lambda: selfcheck._item("c", "C", "bad", "boom"),
    ))
    body = selfcheck.run()
    assert body["level"] == "bad" and body["ok"] is False
    assert body["bad"] == ["c"]
    assert body["degraded"] == ["b", "c"]


def test_selfcheck_endpoint(client):
    r = client.get("/api/selfcheck")
    assert r.status_code == 200
    body = r.json()
    assert len(body["items"]) == 5
    assert "env" in body


def test_selfcheck_corpus_is_readonly():
    """体检不许把索引建起来——否则"检查一下"本身要花 10 s。"""
    before = cog._DOC_INDEX.get("sections") or []
    selfcheck._corpus()
    after = cog._DOC_INDEX.get("sections") or []
    assert before == after


def test_selfcheck_relay_dead_only_bad_when_relay_in_use(monkeypatch):
    """单机没配中继时，历史死信只是残渣，报 bad 等于教人无视警报。"""
    monkeypatch.setattr("app.revrelay.stats", lambda conn=None: {
        "ready": True, "events": 0, "head": 0, "keep": 5000})
    monkeypatch.setattr("app.revrelay.relay_callback", lambda: "")
    import app.db as dbm

    class _C:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def execute(self, *a, **k):
            class R(dict):
                pass
            return [R(status="dead", n=15)]

    monkeypatch.setattr(dbm, "get_conn", lambda: _C())
    item = selfcheck._relay()
    assert item["level"] == "warn"
    assert item["role"] == "off"


@pytest.fixture()
def tiny_docs(tmp_path, monkeypatch):
    d = tmp_path / "docs"
    d.mkdir()
    (d / "a.md").write_text("# 颜色\n\n工作台的主色是蓝色 #2f6bff，深色背景。\n\n# 导航\n\n顶部导航固定 44px。",
                            encoding="utf-8")
    (d / "b.md").write_text("# 限速\n\n令牌桶算法做全局限速，每秒补令牌。", encoding="utf-8")
    monkeypatch.setenv("COGNITION_DOC_ROOTS", str(d))
    monkeypatch.setenv("WORKBENCH_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setenv("COGNITION_EVAL_ISOLATION", "0")
    monkeypatch.delenv("COGNITION_LEX_CACHE", raising=False)
    cog._DOC_INDEX.update(key=None, sections=[], tok_sets=None, tok_n=0, cooc=None)
    yield d
    cog._DOC_INDEX.update(key=None, sections=[], tok_sets=None, tok_n=0, cooc=None)


def test_lex_cache_roundtrip(tiny_docs):
    secs = cog._corpus()
    cog._tok_index(secs)
    info = cog.lex_cache_info()
    assert info.get("sections") == len(secs)
    fp = cog._DOC_INDEX["fp"]
    assert fp

    # 模拟新进程：清掉内存里的分词结果，只留指纹，再从磁盘载回
    for k in ("tok_sets", "tok_counts", "tok_dl", "tok_avgdl", "lower", "nospace",
              "tok_idf", "tok_hi", "tok_n", "tok_df", "cooc"):
        cog._DOC_INDEX.pop(k, None)
    t0 = time.perf_counter()
    sets, idf, hi = cog._tok_index(secs)
    ms = (time.perf_counter() - t0) * 1000
    assert cog._DOC_INDEX["cache"]["hit"] is True
    assert len(sets) == len(secs)
    assert cog._DOC_INDEX["fp"] == fp
    assert ms < 2000


def test_lex_cache_invalidated_by_content_change(tiny_docs):
    secs = cog._corpus()
    cog._tok_index(secs)
    fp1 = cog._DOC_INDEX["fp"]
    time.sleep(0.01)
    (tiny_docs / "b.md").write_text("# 限速\n\n改用漏桶算法，按秒排水。", encoding="utf-8")
    cog._DOC_INDEX.update({"key": None, "sections": []})
    secs2 = cog._corpus()
    cog._tok_index(secs2)
    assert cog._DOC_INDEX["fp"] != fp1          # 指纹必须随 mtime/size 变
    assert cog._DOC_INDEX["cache"]["hit"] is False


def test_lex_cache_can_be_disabled(tiny_docs, monkeypatch):
    monkeypatch.setenv("COGNITION_LEX_CACHE", "0")
    cog._DOC_INDEX.pop("cache", None)      # 上一条用例遗留的读数，不是本条的
    secs = cog._corpus()
    cog._tok_index(secs)
    assert cog._DOC_INDEX.get("cache") is None
    assert cog.lex_cache_info() == {} or cog.lex_cache_info().get("sections") in (None, 0, len(secs))


def test_cooc_is_lazy(tiny_docs):
    """EXPAND_MODE=off 时共现表一次都不该建（R91 的固定成本就在这）。"""
    secs = cog._corpus()
    cog._tok_index(secs)
    assert cog._DOC_INDEX.get("cooc") is None
    cog._cooc()
    assert cog._DOC_INDEX.get("cooc") is not None
