import os


def parse_pdf(path):
    try: import fitz
    except ImportError: return ""
    doc = fitz.open(path)
    text = "\n".join(p.get_text() for p in doc)
    doc.close()
    return text


def parse_docx(path):
    try: from docx import Document
    except ImportError: return ""
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts.append("\t".join(c.text for c in row.cells))
    return "\n".join(parts)


def parse_image(path):
    """图片 OCR。OCR 不可用（未装 tesseract/语言包）不是导入失败的理由：
    返回空串，图片本身仍可正常入库与预览，只是检索不到文字。"""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    try:
        return pytesseract.image_to_string(Image.open(path), lang="chi_sim+eng")
    except Exception:
        return ""


def parse_text(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def parse_any(path, mime=""):
    """统一入口：任何解析器的异常都不应让导入失败（文件本身仍是有效资产）。"""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf" or "pdf" in (mime or ""): return parse_pdf(path)
        if ext == ".docx": return parse_docx(path)
        if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"): return parse_image(path)
        if ext in (".txt", ".md", ".json", ".csv", ".log", ".py", ".sql", ".yml", ".yaml"): return parse_text(path)
    except Exception:
        return ""
    return ""
