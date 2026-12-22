"""R51：OCR / docx 的表格结构还原。

以前扫描件里的表格只剩一串散字（「料号 数量 单价 4620 38.5」），行列关系全丢，
模型再聪明也猜不出哪个数字属于哪一列。这里钉住三件事：

1. 行列还原是**确定**的（同样一堆框 → 同样的 markdown）；
2. 不像表格的东西**不许硬套表格**（返回 None，退回原样一行一条）；
3. 段落与表格混排时，段落还在、表格按位置插进去，且计数只算真表格。
"""

from __future__ import annotations

import zipfile

import pytest

from app import doc_read


def _box(text, x0, cy, w=60.0, h=20.0):
    return {"text": text, "x0": x0, "x1": x0 + w, "y0": cy - h / 2, "y1": cy + h / 2,
            "cy": cy, "h": h}


def _table_boxes():
    """3 行 × 3 列的小表：料号 / 数量 / 单价。"""
    rows = [["料号", "数量", "单价"], ["M-1001", "120", "38.5"], ["M-1002", "80", "41.0"]]
    boxes = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            boxes.append(_box(cell, 80 + c * 200, 100 + r * 40))
    return boxes


def test_rows_and_table_markdown():
    boxes = _table_boxes()
    rows = doc_read.group_rows(boxes)
    assert len(rows) == 3 and all(len(r["items"]) == 3 for r in rows)
    md = doc_read.table_from_rows(rows, page_w=1000)
    assert md and md.count("\n") == 3          # 表头 + 分隔 + 2 数据行 → 4 行 3 个换行
    lines = md.splitlines()
    assert lines[0].strip() == "| 料号 | 数量 | 单价 |"
    assert lines[1].strip() == "| --- | --- | --- |"
    assert "M-1001" in lines[2] and "38.5" in lines[2]
    assert "M-1002" in lines[3]


def test_not_a_table_returns_none():
    # 只有两行：两行两格不叫表
    two = [_box("a", 80, 100), _box("b", 300, 100), _box("c", 80, 140), _box("d", 300, 140)]
    assert doc_read.table_from_rows(doc_read.group_rows(two), 1000) is None
    # 每行只有一格：这是正文，不是表
    prose = [_box(f"第{i}行正文", 80, 100 + i * 40) for i in range(5)]
    assert doc_read.table_from_rows(doc_read.group_rows(prose), 1000) is None


def test_rebuild_keeps_prose_and_places_table():
    boxes = [_box("报价单（2024）", 80, 40)]
    boxes += _table_boxes()
    boxes.append(_box("以上含税。", 80, 240))
    text, n = doc_read.rebuild_tables(boxes, page_w=1000)
    assert n == 1
    lines = text.splitlines()
    assert lines[0] == "报价单（2024）"
    assert lines[1].startswith("| 料号")
    assert lines[-1] == "以上含税。"


def test_docx_table_becomes_markdown(tmp_path):
    cells = "".join(
        f"<w:tr>{''.join(f'<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>' for t in row)}</w:tr>"
        for row in [["工序", "工时"], ["粗铣", "12 min"], ["精铣", "8 min"]])
    body = ('<w:p><w:r><w:t>加工工艺卡</w:t></w:r></w:p>'
            f"<w:tbl>{cells}</w:tbl>"
            '<w:p><w:r><w:t>备注：含装夹</w:t></w:r></w:p>')
    p = tmp_path / "card.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml",
                   '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                   f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    d = doc_read.extract(str(p))
    assert d["tables"] == 1
    assert "| 工序 | 工时 |" in d["text"]
    assert "| 粗铣 | 12 min |" in d["text"]
    # 段落仍在，且顺序对
    assert d["text"].index("加工工艺卡") < d["text"].index("| 工序") < d["text"].index("备注")
    assert "识别到 1 张表" in doc_read.summary(d)


@pytest.mark.skipif(not doc_read.ocr_ready(), reason="本机没有 OCR 引擎")
def test_scanned_table_image_is_rebuilt(tmp_path):
    """真跑一遍 OCR：画一张带网格的表格图，要求还原出竖线。"""
    import fitz
    png = tmp_path / "table.png"
    doc = fitz.open()
    page = doc.new_page(width=520, height=240)
    font = fitz.Font(fontfile=r"C:\Windows\Fonts\msyh.ttc")
    tw = fitz.TextWriter(page.rect)
    x0, y0, cw, rh = 40, 40, 140, 50
    for r in range(3):
        page.draw_line((x0, y0 + r * rh), (x0 + cw * 3, y0 + r * rh), width=1)
    for c in range(4):
        page.draw_line((x0 + c * cw, y0), (x0 + c * cw, y0 + rh * 3), width=1)
    page.draw_line((x0, y0 + rh * 3), (x0 + cw * 3, y0 + rh * 3), width=1)
    data = [["LOT", "QTY", "PRICE"], ["A100", "120", "38.5"], ["A200", "80", "41.0"]]
    for r, row in enumerate(data):
        for c, cell in enumerate(row):
            tw.append((x0 + c * cw + 12, y0 + r * rh + 33), cell, font=font, fontsize=15)
    tw.write_text(page)
    page.get_pixmap(dpi=150).save(str(png))
    doc.close()

    d = doc_read.extract(str(png))
    assert d.get("tables") == 1
    assert "|" in d["text"]
    flat = d["text"].replace(" ", "")
    assert "A100" in flat and "38.5" in flat
