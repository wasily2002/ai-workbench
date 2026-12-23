# -*- coding: utf-8 -*-
"""R77 外部记忆 M_net：三级检索（memory → doc → web）+ 检索落库 + 记忆复利。

论文 R75-PAPER §3.2（外存带宽）§3.4（快慢双速）的可运行对应物。
只碰 COGNITION_DB / COGNITION_DOC_ROOTS / COGNITION_WEB 三个环境变量指向的临时资源，
不读主库、不联网（COGNITION_WEB=0 强制离线，web 层走降级路径）。
"""
import os
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.gettempdir())
os.environ.setdefault("COGNITION_DB", str(TMP / "cg-test-r77.db"))
if os.path.exists(os.environ["COGNITION_DB"]):
    os.remove(os.environ["COGNITION_DB"])
os.environ["COGNITION_KEY"] = str(TMP / "cg-test-r77.key")
os.environ["COGNITION_WEB"] = "0"          # 本机不联网，测试固定离线

DOCS = TMP / "cg-r77-docs"
DOCS.mkdir(exist_ok=True)
(DOCS / "quote.md").write_text(
    "# 报价页\n\n报价页默认只显示上传入口。上传解析成功后，才展示解析结果与报价明细。\n\n"
    "# 跑道\n\n跑道长 900 米，宽 30 米，磁方位 270 度。\n", encoding="utf-8")
(DOCS / "unrelated.md").write_text(
    "# 无关文档\n\n今天天气不错，适合出去走走，公园里有很多树。\n", encoding="utf-8")
os.environ["COGNITION_DOC_ROOTS"] = str(DOCS)

from app import cognition as cg  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_memory(monkeypatch):
    # pytest 同进程共享 os.environ：别的测试模块也会改 COGNITION_DOC_ROOTS，逐用例重新钉住
    monkeypatch.setenv("COGNITION_DOC_ROOTS", str(DOCS))
    monkeypatch.setenv("COGNITION_WEB", "0")
    cg._DOC_INDEX.update(key=None, sections=[], idf={}, idf_hi=0.0)
    with cg._db() as c:
        c.execute("DELETE FROM cognition_memory")
        c.execute("DELETE FROM cognition_log")
        c.commit()
    yield


def test_doc_lookup_finds_paragraph_not_whole_file():
    hits = cg.doc_lookup("报价页默认显示什么")
    assert hits, "docs 根里明明写了这句话，必须能查到"
    top = hits[0]
    assert top["tier"] == "doc"
    assert top["title"].endswith("quote.md")
    assert "上传入口" in top["snippet"], "返回的是命中的那一段，不是整篇"
    assert top["url"].startswith("file:///")


def test_doc_lookup_returns_nothing_for_offtopic():
    assert cg.doc_lookup("唐朝有多少位皇帝") == []


def test_lookup_tiers_offline_degrades_without_faking():
    got = cg.lookup("报价页默认显示什么", budget=3)
    assert got["hits"], "doc 层必须命中"
    assert got["tiers"][0] == "doc"
    assert "web:offline" in got["tiers"], "无 provider 时要显式标 offline，而不是假装查过"
    assert got["web_error"] == ""


def test_lookup_writes_signed_memory_with_source():
    got = cg.lookup("报价页默认显示什么", budget=3)
    assert got["stored"], "查得即落库：命中的每一条都要进签名快记忆"
    mid = got["stored"][0]["id"]
    hit = [m for m in cg.recall("报价页默认显示什么", k=5) if m["id"] == mid]
    assert hit and hit[0]["verified"] is True
    assert hit[0]["source_uri"].startswith("file:///"), "记忆必须带得来处，否则和幻觉不可分"


def test_memory_confidence_saturates_on_repeat_question():
    text = "报价页默认显示什么"
    assert cg.memory_confidence(text) == 0.0, "第一次问，本机还不知道"
    cg.lookup(text)
    assert cg.memory_confidence(text) >= 0.86 - 1e-9, "同一句话再问，必须直接算知道"


def test_recall_scores_max_of_key_and_value():
    """打分取 key/value 的较大者：长正文不能把相似度稀释掉（R77 的根因修复）。"""
    cg.remember("跑道多长", "跑道长 900 米。" + "补充说明" * 200)
    top = cg.recall("跑道多长", k=1)[0]
    assert top["score"] == pytest.approx(1.0), "问句原样命中，分数必须等于 1，不能被长正文拉到 lookup 区间"


def test_judge_prefers_signed_memory_over_rerouting():
    """查过一次并落库 → 下一问直接走记忆，不再重复检索（记忆复利）。

    不断言第一问落在 lookup 还是 unknown：那取决于本机路由库，
    这里只锁定「记忆优先」这条契约。
    """
    text = "报价页默认显示什么"
    assert cg.judge(text)["from_memory"] is False, "没查过就问，不能声称知道"
    cg.lookup(text)                     # 相当于第一次真的去查了并落库
    got = cg.judge(text)
    assert got["state"] == cg.KNOW, "查过一遍之后必须直接知道"
    assert got["from_memory"] is True and got["looked_up"] is False
    assert got["tiers"] == ["memory"]
    assert got["refs"] and got["refs"][0]["tier"] == "memory"


def test_judge_contract_fields_present():
    out = cg.judge("报价页默认显示什么")
    for k in ("state", "score", "gap", "surprise", "tau", "looked_up",
              "from_memory", "tiers", "web_error", "refs", "text"):
        assert k in out, f"前端认知芯片依赖字段 {k}"


def test_offline_never_pretends_web_success():
    """没有网络时，refs 里绝不能出现 tier=web 的条目。"""
    cg.judge("报价页默认显示什么")
    for m in cg.recall("报价页默认显示什么", k=20):
        assert "【" in m["value"], "落库正文以来源标题开头，便于溯源"
    refs = cg.judge("报价页默认显示什么")["refs"]
    assert not [r for r in refs if r["tier"] == "web"]
