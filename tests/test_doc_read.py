"""R39/R40：PDF / docx / 图片的正文抽取与 OCR，以及本机模型清单切换。"""
import zipfile

import pytest

from app import doc_read


def _pdf(path, lines):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    y = 100
    for t in lines:
        page.insert_text((72, y), t, fontsize=12)
        y += 24
    doc.save(str(path))
    doc.close()


def _docx(path, lines):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in lines)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
            'package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
            f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>',
        )


def _png(path, text):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    font = fitz.Font(fontfile=r"C:\Windows\Fonts\msyh.ttc")
    tw = fitz.TextWriter(page.rect)
    tw.append((72, 120), text, font=font, fontsize=20)
    tw.write_text(page)
    page.get_pixmap(dpi=150).save(str(path))
    doc.close()


def _scan_pdf(path, lines):
    """造一份「扫描件」：先把字画成图，再把图塞进 PDF —— 没有文本层。"""
    import fitz
    font = fitz.Font(fontfile=r"C:\Windows\Fonts\msyh.ttc")
    src = fitz.open()
    sp = src.new_page()
    tw = fitz.TextWriter(sp.rect)
    y = 100
    for t in lines:
        tw.append((72, y), t, font=font, fontsize=14)
        y += 34
    tw.write_text(sp)
    png = str(path) + ".png"
    sp.get_pixmap(dpi=150).save(png)
    out = fitz.open()
    op = out.new_page(width=sp.rect.width, height=sp.rect.height)
    op.insert_image(op.rect, filename=png)
    out.save(str(path))
    out.close()
    src.close()


def test_pdf_text(tmp_path):
    p = tmp_path / "quote.pdf"
    _pdf(p, ["Quote No.2024-1123", "Material 6061  qty 120", "Unit 38.5  Total 4620"])
    d = doc_read.extract(str(p))
    assert d["kind"] == "pdf"
    assert d["pages"] == 1
    assert "2024-1123" in d["text"] and "4620" in d["text"]
    assert d["scanned"] is False
    s = doc_read.summary(d)
    assert "pdf" in s and "1 页" in s


def test_docx_text(tmp_path):
    p = tmp_path / "spec.docx"
    _docx(p, ["Joint spec V2", "Torque 0.8 Nm", "Repeatability +/-0.05 mm"])
    d = doc_read.extract(str(p))
    assert d["kind"] == "docx"
    assert "Joint spec V2" in d["text"]
    assert "Repeatability" in d["text"]


def test_missing_file(tmp_path):
    with pytest.raises(doc_read.DocError) as e:
        doc_read.extract(str(tmp_path / "nope.pdf"))
    assert e.value.code in ("not_found", "unsupported", "bad_pdf")


def test_unsupported_ext(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("hi", encoding="utf-8")
    with pytest.raises(doc_read.DocError) as e:
        doc_read.extract(str(p))
    assert e.value.code == "unsupported"


def test_garbage_pdf(tmp_path):
    p = tmp_path / "broken.pdf"
    p.write_bytes(b"%PDF-1.4 not really a pdf")
    with pytest.raises(doc_read.DocError) as e:
        doc_read.extract(str(p))
    assert e.value.code in ("bad_pdf", "no_pdf_engine", "no_ocr_engine")


def test_image_ocr(tmp_path):
    """图片走 OCR：造一张 PNG，能认出关键数字即可。"""
    png = tmp_path / "shot.png"
    _png(png, "Total 4620 CNY")
    d = doc_read.extract(str(png))
    assert d["kind"] == "image" and d["ocr"] is True
    assert "4620" in d["text"].replace(" ", "")


def test_scanned_pdf_uses_ocr(tmp_path):
    p = tmp_path / "scan.pdf"
    _scan_pdf(p, ["Quote 2024-1123", "Total 4620"])
    d = doc_read.extract(str(p))
    assert d["kind"] == "pdf" and d["ocr"] is True
    assert "4620" in d["text"].replace(" ", "")


def test_scanned_pdf_without_ocr(tmp_path):
    p = tmp_path / "scan2.pdf"
    _scan_pdf(p, ["x 1"])
    d = doc_read.extract(str(p), ocr=False)
    assert d["scanned"] is True and not d.get("ocr")


def test_models_list_and_use(tmp_path, monkeypatch):
    from app import ai_local
    monkeypatch.setenv("AI_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("AI_LOCAL_MODEL", "")
    monkeypatch.setattr(ai_local, "_PREFERRED", "", raising=False)
    # R62.1：适配器选择会落盘，测试里把 pin 指到 tmp，别让本机的真实 pin 影响判定
    monkeypatch.setenv("AI_LORA_PIN_FILE", str(tmp_path / "pin.json"))
    monkeypatch.setattr(ai_local, "_LORA_PIN", "", raising=False)
    for name in ("a-1.5b.gguf", "b-3b.gguf", "c-mmproj-f16.gguf", "d-moondream.gguf"):
        (tmp_path / name).write_bytes(b"x" * 2048)

    names = [m["name"] for m in ai_local.list_models()]
    assert "c-mmproj-f16.gguf" not in names          # 视觉投影层不当模型
    assert "a-1.5b.gguf" in names and "b-3b.gguf" in names
    assert [m["name"] for m in ai_local.list_models() if m["current"]] == ["a-1.5b.gguf"]
    assert [m for m in ai_local.list_models() if m["name"] == "d-moondream.gguf"][0]["vision"] is True

    r = ai_local.use_model("3b")
    assert r["ok"] is True and r["model"] == "b-3b.gguf"
    assert [m["name"] for m in ai_local.list_models() if m["current"]] == ["b-3b.gguf"]
    with pytest.raises(KeyError):
        ai_local.use_model("no-such-model")
    ai_local._PREFERRED = ""
