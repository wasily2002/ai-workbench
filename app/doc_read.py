"""R39：附件里最难啃的那类——PDF（以及 docx 的纯文本）。

副驾此前的 file.read 只认 UTF-8 文本，二进制一律 415。可企业里真正会拖进来的
是报价单、图纸说明、招标文件，全是 PDF。这里用本机已有的 PyMuPDF 抽文本层，
并老实标出"这份是扫描件、没有文本层"——不假装读懂了。
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

MAX_PAGES = 40
MAX_CHARS = 60000


class DocError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(code)
        self.code = code
        self.message = message or code


def _pdf(path: Path) -> dict:
    try:
        import fitz  # PyMuPDF
    except Exception as e:                      # 没装就老实说，不要退回乱码
        raise DocError("no_pdf_engine", f"缺少 PyMuPDF：{e}")
    try:
        doc = fitz.open(str(path))
    except Exception as e:                      # 加密 / 损坏 / 其实不是 pdf
        raise DocError("bad_pdf", f"打不开这个 PDF：{e}")
    try:
        pages = []
        chars = 0
        for i, page in enumerate(doc):
            if i >= MAX_PAGES:
                break
            t = page.get_text("text") or ""
            pages.append(t)
            chars += len(t)
        text = "\n\n".join(p.strip() for p in pages if p.strip())
        meta = {"pages": doc.page_count, "read_pages": len(pages)}
    finally:
        doc.close()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    scanned = chars < 20 * max(1, meta["read_pages"])
    return {"kind": "pdf", "text": text, "scanned": scanned, **meta}


def _docx(path: Path) -> dict:
    """docx 是 zip：只取 word/document.xml 里的 <w:t>，不上第三方依赖。"""
    with zipfile.ZipFile(path) as z:
        try:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        except KeyError:
            raise DocError("bad_docx", "不是合法的 docx（缺 word/document.xml）")
    paras = re.split(r"</w:p>", xml)
    out = []
    for p in paras:
        seg = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        seg = re.sub(r"<[^>]+>", "", seg).strip()
        if seg:
            out.append(seg)
    text = "\n".join(out)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    return {"kind": "docx", "text": text, "pages": None, "scanned": not text}


def extract(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise DocError("not_found", f"不存在：{p}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        d = _pdf(p)
    elif ext == ".docx":
        d = _docx(p)
    else:
        raise DocError("unsupported", f"不支持的文档类型：{ext or '无扩展名'}")
    d.update({"path": str(p), "bytes": p.stat().st_size})
    return d


def summary(d: dict, head: int = 400) -> str:
    name = re.sub(r"^\d{14}_", "", os.path.basename(d["path"]))   # 去掉上传时加的时间戳前缀
    bits = [f"《{name}》：{d['kind']}"]
    if d.get("pages"):
        bits.append(f"{d['pages']} 页（读了 {d.get('read_pages', d['pages'])} 页）")
    bits.append(f"{d['bytes']} 字节")
    if d.get("scanned"):
        bits.append("**没有文本层（扫描件），需要 OCR 才能读内容**")
    else:
        bits.append(f"正文 {len(d['text'])} 字")
    head_txt = (d.get("text") or "")[:head].replace("\n", " ⏎ ")
    return "，".join(bits) + (f"。开头：{head_txt}" if head_txt else "")
