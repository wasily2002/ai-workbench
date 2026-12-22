"""R39/R40：把「企业真正会拖进来的东西」读成文字。

- `.pdf`：先用 PyMuPDF 抽文本层；整份平均每页不足 20 字 → 判扫描件，转 OCR（RapidOCR，150 dpi，约 5 s/页）。
- `.docx`：zip 里读 `word/document.xml` 的 `<w:t>`，不引第三方依赖。
- `.png/.jpg/.jpeg/.webp/.bmp/.tif`：直接 OCR。

两条底线：
1. **不装懂**：没有文本层又没 OCR 引擎，就明说「需要 OCR」，不返回空串冒充读过了。
2. **不无限花钱**：页数、字数、OCR 页数都有上限，超了截断并在摘要里写清。
"""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from pathlib import Path

MAX_PAGES = 40
MAX_CHARS = 60000
MAX_OCR_PAGES = 5          # OCR 约 5 s/页，超过 5 页就开始等得不合理
OCR_DPI = 150

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")

_ENGINE = None             # RapidOCR 实例（首次 OCR 时才加载，约 0.8 s）


class DocError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(code)
        self.code = code
        self.message = message or code


# ---------------- OCR ----------------

def ocr_ready() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _engine():
    global _ENGINE
    if _ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as e:
            raise DocError("no_ocr_engine", f"缺少 OCR 引擎：{e}")
        _ENGINE = RapidOCR()
    return _ENGINE


def _ocr_file(path: str) -> str:
    res, _ = _engine()(path)
    lines = [r[1] for r in (res or []) if len(r) > 1 and r[1]]
    return "\n".join(lines)


def _ocr_pdf_page(page) -> str:
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        page.get_pixmap(dpi=OCR_DPI).save(tmp)
        return _ocr_file(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------- 各类型 ----------------

def _pdf(path: Path, ocr: bool = True, ocr_from: int = 0, ocr_budget: int | None = None) -> dict:
    try:
        import fitz  # PyMuPDF
    except Exception as e:
        raise DocError("no_pdf_engine", f"缺少 PyMuPDF：{e}")
    try:
        doc = fitz.open(str(path))
    except Exception as e:                      # 加密 / 损坏 / 其实不是 pdf
        raise DocError("bad_pdf", f"打不开这个 PDF：{e}")
    try:
        pages, chars = [], 0
        for i, page in enumerate(doc):
            if i >= MAX_PAGES:
                break
            t = page.get_text("text") or ""
            pages.append(t)
            chars += len(t)
        text = "\n\n".join(p.strip() for p in pages if p.strip())
        meta = {"pages": doc.page_count, "read_pages": len(pages)}
        scanned = chars < 20 * max(1, meta["read_pages"])
        ocr_used, ocr_pages = False, 0
        if scanned and ocr:
            if not ocr_ready():
                raise DocError("no_ocr_engine", "这是扫描件，且本机没有 OCR 引擎（rapidocr_onnxruntime）")
            budget = MAX_OCR_PAGES if ocr_budget is None else max(1, int(ocr_budget))
            start = max(0, min(int(ocr_from or 0), doc.page_count))
            end = min(doc.page_count, start + budget)
            out = []
            for i in range(start, end):
                txt = _ocr_pdf_page(doc[i])
                if txt.strip():
                    out.append(txt.strip())
                ocr_pages += 1
            text = "\n\n".join(out)
            ocr_used = True
            scanned = not text.strip()
        if ocr_used:
            meta["ocr"] = True
            meta["ocr_pages"] = ocr_pages
            meta["ocr_from"] = start
            meta["ocr_to"] = end
            # 还有没读的页，就把下一页页码带出去 —— 前端/副驾据此给「继续读」
            # next_page 用 1 起算的页码（给人看、给「继续读」用），ocr_from 仍是 0 起算
            meta["next_page"] = (end + 1) if end < doc.page_count else None
            meta["truncated_pages"] = max(0, doc.page_count - end)
    finally:
        doc.close()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    return {"kind": "pdf", "text": text, "scanned": scanned, **meta}


def _docx(path: Path) -> dict:
    """docx 是 zip：只取 word/document.xml 里的 <w:t>，不上第三方依赖。"""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except KeyError:
        raise DocError("bad_docx", "不是合法的 docx（缺 word/document.xml）")
    except zipfile.BadZipFile as e:
        raise DocError("bad_docx", f"不是合法的 docx：{e}")
    out = []
    for p in re.split(r"</w:p>", xml):
        seg = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        seg = re.sub(r"<[^>]+>", "", seg).strip()
        if seg:
            out.append(seg)
    text = "\n".join(out)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    return {"kind": "docx", "text": text, "pages": None, "scanned": not text}


def _image(path: Path, ocr: bool = True) -> dict:
    if not ocr:
        raise DocError("ocr_disabled", "图片需要 OCR 才能读文字")
    if not ocr_ready():
        raise DocError("no_ocr_engine", "本机没有 OCR 引擎（rapidocr_onnxruntime）")
    text = _ocr_file(str(path))
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    return {"kind": "image", "text": text, "pages": 1, "read_pages": 1,
            "scanned": not text.strip(), "ocr": True, "ocr_pages": 1}


def extract(path: str, ocr: bool = True, ocr_from: int = 0,
            ocr_pages: int | None = None) -> dict:
    p = Path(path)
    if not p.exists():
        raise DocError("not_found", f"不存在：{p}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        d = _pdf(p, ocr=ocr, ocr_from=ocr_from, ocr_budget=ocr_pages)
    elif ext == ".docx":
        d = _docx(p)
    elif ext in IMAGE_EXT:
        d = _image(p, ocr=ocr)
    else:
        raise DocError("unsupported", f"不支持的文档类型：{ext or '无扩展名'}")
    d.update({"path": str(p), "bytes": p.stat().st_size})
    return d


def summary(d: dict, head: int = 400) -> str:
    # 去掉上传时加的时间戳前缀，别让人以为文件叫这个名字
    name = re.sub(r"^\d{14}_", "", os.path.basename(d["path"]))
    bits = [f"《{name}》：{d['kind']}"]
    if d.get("pages"):
        bits.append(f"{d['pages']} 页（读了 {d.get('read_pages', d['pages'])} 页）")
    bits.append(f"{d['bytes']} 字节")
    if d.get("ocr"):
        if d["kind"] == "image":
            bits.append("OCR 识别")
        elif d.get("truncated_pages"):
            a = int(d.get("ocr_from") or 0) + 1
            b = int(d.get("ocr_to") or d["ocr_pages"])
            bits.append(f"扫描件，已 OCR 第 {a}–{b} 页，还剩 {d['truncated_pages']} 页"
                        f"（说「继续读」就接着读第 {d.get('next_page', b + 1)} 页起）")
        else:
            bits.append(f"扫描件，已 OCR {d['ocr_pages']} 页（全部）")
    if d.get("scanned"):
        bits.append("**没有文本层（扫描件），需要 OCR 才能读内容**")
    else:
        bits.append(f"正文 {len(d['text'])} 字")
    head_txt = (d.get("text") or "")[:head].replace("\n", " ⏎ ")
    return "，".join(bits) + (f"。开头：{head_txt}" if head_txt else "")
