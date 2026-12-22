"""R46：负样本分档（人工踩 / 动作失败）+ 扫描件分页继续读。

分档的意义：环境导致的失败（文件路径写错、模型没加载）不等于「你理解错了」，
不该和用户亲手点的踩享受同一个权重。
"""
import uuid

from app import doc_read, evolve


def _tool(base="compute.ledger"):
    """每个用例用自己的工具名：负样本按工具聚合，共用工具会互相串味。"""
    return f"{base}.{uuid.uuid4().hex[:6]}"


def _idx(text, *tools):
    return [{"id": i + 1, "text": text, "tool": t, "args": {}, "weight": 1,
             "source": "run", "vec": []} for i, t in enumerate(tools)]


def test_human_dislike_weighs_more_than_action_failure(client):
    tool = _tool()
    evolve.capture("看看算力账本第 1 次", tool, {}, ok=False, source="run")
    fail_pen, _ = evolve.negative_penalty("看看算力账本第 1 次", tool)
    evolve.capture("看看算力账本呐", tool, {}, ok=False, source="feedback")
    human_pen, human_hit = evolve.negative_penalty("看看算力账本呐", tool)
    assert 0 < fail_pen < human_pen <= evolve.NEG_W + 1e-9
    assert human_hit == "看看算力账本呐"


def test_action_failure_alone_does_not_flatten_a_tool(client):
    tool = _tool()
    text = "看看算力账本第 2 次"
    before = evolve.hybrid_rank(text, vec=[0.0], index=_idx(text, tool))[0]["score"]
    evolve.capture(text, tool, {}, ok=False, source="run")
    after = evolve.hybrid_rank(text, vec=[0.0], index=_idx(text, tool))[0]["score"]
    # 失败样本也扣分，但按 0.55 权重打折，明显轻于人工踩
    assert after < before
    assert before - after <= evolve.NEG_W * evolve.NEG_KIND_W["fail"] + 1e-6


def test_negative_index_marks_kind(client):
    tool = _tool("files.search")
    evolve.capture("把上周的图纸列出来", tool, {}, ok=False, source="run")
    evolve.capture("把上月的图纸列出来", tool, {}, ok=False, source="feedback")
    rows = evolve.negative_index().get(tool) or []
    weights = {round(w, 2) for _t, _b, w in rows}
    assert 1.0 in weights and round(evolve.NEG_KIND_W["fail"], 2) in weights


# ---------------- 扫描件分页 ----------------

def _scanned_pdf(tmp_path, pages=3):
    fitz = __import__("fitz")
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=595, height=842)
    p = tmp_path / "scan3.pdf"
    doc.save(str(p))
    doc.close()
    return str(p)


def test_pdf_ocr_pages_and_next_page(tmp_path, monkeypatch):
    path = _scanned_pdf(tmp_path, 3)
    monkeypatch.setattr(doc_read, "ocr_ready", lambda: True)
    monkeypatch.setattr(doc_read, "_ocr_pdf_page", lambda page: (f"第{page.number + 1}页正文", 0))
    d = doc_read.extract(path, ocr_pages=2)
    assert d["ocr_pages"] == 2 and d["ocr_from"] == 0 and d["ocr_to"] == 2
    assert d["next_page"] == 3 and d["truncated_pages"] == 1
    assert "继续读" in doc_read.summary(d)

    d2 = doc_read.extract(path, ocr_from=d["next_page"] - 1, ocr_pages=2)
    assert d2["ocr_from"] == 2 and d2["ocr_pages"] == 1
    assert d2["next_page"] is None and d2["truncated_pages"] == 0


def test_continue_read_is_planned(client):
    from app import ai_copilot
    base = ai_copilot.plan("继续读")
    assert base and base[0]["tool"] == "doc.resume"
    paged = ai_copilot.plan("接着读第 7 页")
    assert paged and paged[0]["tool"] == "doc.resume" and paged[0]["args"]["page"] == 7


def test_resume_without_history_says_so(client):
    from app import ai_copilot
    ai_copilot._DOC_RESUME.update(path=None, next_page=None)
    out = ai_copilot.SKILLS["doc.resume"]["run"]({})
    assert "还没读过" in out["text"]
