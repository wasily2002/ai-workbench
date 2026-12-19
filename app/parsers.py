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
    try:
        import pytesseract
        from PIL import Image
    except ImportError: return ""
    return pytesseract.image_to_string(Image.open(path), lang="chi_sim+eng")


def parse_text(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def parse_any(path, mime=""):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf" or "pdf" in (mime or ""): return parse_pdf(path)
    if ext == ".docx": return parse_docx(path)
    if ext in (".png", ".jpg", ".jpeg", ".webp"): return parse_image(path)
    if ext in (".txt", ".md", ".json", ".csv", ".log"): return parse_text(path)
    return ""
