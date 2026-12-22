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


def _ocr_boxes(path: str) -> list[dict]:
    """R51：不再只要文字，连**框**一起要——表格结构只能从框里还原。"""
    res, _ = _engine()(path)
    out = []
    for r in (res or []):
        if len(r) < 2 or not r[1]:
            continue
        box = r[0]
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append({"x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys),
                    "cy": (min(ys) + max(ys)) / 2.0, "h": max(ys) - min(ys), "text": r[1]})
    return out


def group_rows(boxes: list[dict], tol: float | None = None) -> list[dict]:
    """把 OCR 框按纵向中心聚成「行」，行内按 x 排序。tol 默认取字高中位数的 0.55。"""
    if not boxes:
        return []
    hs = sorted(b["h"] for b in boxes)
    med_h = hs[len(hs) // 2] or 10.0
    tol = tol if tol is not None else max(3.0, med_h * 0.55)
    rows: list[dict] = []
    for b in sorted(boxes, key=lambda b: b["cy"]):
        if rows and abs(b["cy"] - rows[-1]["cy"]) <= tol:
            rows[-1]["items"].append(b)
            items = rows[-1]["items"]
            rows[-1]["cy"] = sum(i["cy"] for i in items) / len(items)
        else:
            rows.append({"cy": b["cy"], "items": [b]})
    for r in rows:
        r["items"].sort(key=lambda b: b["x0"])
    return rows


def _cluster_cols(rows: list[dict], page_w: float) -> list[float]:
    """列的 x 中心：把所有行的左边界聚一遍。容忍度按页宽 1.6%（页越宽，字距越大）。"""
    tol = max(6.0, page_w * 0.016)
    xs = sorted(b["x0"] for r in rows for b in r["items"])
    centers: list[list[float]] = []
    for x in xs:
        if centers and x - centers[-1][-1] <= tol:
            centers[-1].append(x)
        else:
            centers.append([x])
    return [sum(c) / len(c) for c in centers]


def table_from_rows(rows: list[dict], page_w: float) -> str | None:
    """几张「行」能不能拼成一张表？能就吐 markdown 表，不能返回 None。

    判据：≥3 行、每行 ≥2 格、列心 ≥2 个，且 ≥70% 的格子能落到某一列上
    （落不上的说明这不是表格，是左右排版的正文）。
    """
    if len(rows) < 3:
        return None
    if sum(1 for r in rows if len(r["items"]) >= 2) < 3:
        return None
    centers = _cluster_cols(rows, page_w)
    if len(centers) < 2:
        return None
    grid: list[list[str]] = []
    hit, total = 0, 0
    for r in rows:
        cells = [""] * len(centers)
        for b in r["items"]:
            total += 1
            idx = min(range(len(centers)), key=lambda i: abs(centers[i] - b["x0"]))
            if abs(centers[idx] - b["x0"]) <= max(12.0, page_w * 0.05):
                hit += 1
            cells[idx] = (cells[idx] + " " + b["text"]).strip() if cells[idx] else b["text"]
        grid.append(cells)
    if total == 0 or hit / total < 0.7:
        return None
    head = grid[0]
    if not any(head):
        return None
    lines = ["| " + " | ".join(c or " " for c in head) + " |",
             "| " + " | ".join("---" for _ in head) + " |"]
    for row in grid[1:]:
        lines.append("| " + " | ".join(c or " " for c in row) + " |")
    return "\n".join(lines)


def rebuild_tables(boxes: list[dict], page_w: float) -> tuple[str, int]:
    """把一页的 OCR 结果重排成文本：连续 ≥3 行且能成表的段落，换成 markdown 表格。

    返回 (文本, 表格数量)。表格之外的文字保持原来的「一行一条」。
    """
    rows = group_rows(boxes)
    out: list[str] = []
    tables = 0
    i = 0
    while i < len(rows):
        # 从这一行开始，尽量往后圈一段「多格行」
        if len(rows[i]["items"]) >= 2:
            j = i
            while j < len(rows) and len(rows[j]["items"]) >= 2:
                j += 1
            block = rows[i:j]
            md = table_from_rows(block, page_w)
            if md:
                out.append(md)
                tables += 1
                i = j
                continue
        out.append(" ".join(b["text"] for b in rows[i]["items"]))
        i += 1
    return "\n".join(out), tables


def _page_width(boxes: list[dict], fallback: float = 1000.0) -> float:
    return max((b["x1"] for b in boxes), default=fallback) or fallback


def _ocr_file(path: str) -> tuple[str, int]:
    """OCR 一张图/一页。返回 (文本, 表格数)：表格按行列还原成 markdown，不再是一串散字。"""
    boxes = _ocr_boxes(path)
    if not boxes:
        return "", 0
    return rebuild_tables(boxes, _page_width(boxes))


def _ocr_pdf_page(page) -> tuple[str, int]:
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
        tables = 0
        if scanned and ocr:
            if not ocr_ready():
                raise DocError("no_ocr_engine", "这是扫描件，且本机没有 OCR 引擎（rapidocr_onnxruntime）")
            budget = MAX_OCR_PAGES if ocr_budget is None else max(1, int(ocr_budget))
            start = max(0, min(int(ocr_from or 0), doc.page_count))
            end = min(doc.page_count, start + budget)
            out = []
            table_n = 0
            for i in range(start, end):
                txt, tb = _ocr_pdf_page(doc[i])
                table_n += tb
                if txt.strip():
                    out.append(txt.strip())
                ocr_pages += 1
            text = "\n\n".join(out)
            ocr_used = True
            scanned = not text.strip()
            tables = table_n
        if ocr_used:
            meta["ocr"] = True
            meta["ocr_pages"] = ocr_pages
            meta["ocr_from"] = start
            meta["ocr_to"] = end
            # 还有没读的页，就把下一页页码带出去 —— 前端/副驾据此给「继续读」
            # next_page 用 1 起算的页码（给人看、给「继续读」用），ocr_from 仍是 0 起算
            meta["next_page"] = (end + 1) if end < doc.page_count else None
            meta["truncated_pages"] = max(0, doc.page_count - end)
            if tables:
                meta["tables"] = tables
    finally:
        doc.close()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    return {"kind": "pdf", "text": text, "scanned": scanned, **meta}


def _docx_tables(xml: str) -> tuple[str, list[str]]:
    """把 <w:tbl> 拆成 markdown 表（R51：docx 的表格以前被压成一串行，行列关系全丢）。

    返回 (去掉表格后的 xml, 按出现顺序排好的 markdown 表)。
    只按行列取字，不管合并单元格与样式——够模型读懂，不够当排版稿。
    """
    blocks: list[str] = []

    def cb(m):
        rows = []
        for tr in re.findall(r"<w:tr[ >].*?</w:tr>", m.group(0), flags=re.S):
            cells = []
            for tc in re.findall(r"<w:tc[ >].*?</w:tc>", tr, flags=re.S):
                seg = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", tc, flags=re.S))
                cells.append(re.sub(r"<[^>]+>", "", seg).strip())
            if any(cells):
                rows.append(cells)
        if len(rows) < 2:
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        md = ["| " + " | ".join(c or " " for c in rows[0]) + " |",
              "| " + " | ".join("---" for _ in range(width)) + " |"]
        md += ["| " + " | ".join(c or " " for c in r) + " |" for r in rows[1:]]
        blocks.append("\n".join(md))
        return f"<w:p><w:t>%%TBL{len(blocks) - 1}%%</w:t></w:p>"

    return re.sub(r"<w:tbl>.*?</w:tbl>", cb, xml, flags=re.S), blocks


def _docx(path: Path) -> dict:
    """docx 是 zip：只取 word/document.xml 里的 <w:t>，不上第三方依赖。"""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except KeyError:
        raise DocError("bad_docx", "不是合法的 docx（缺 word/document.xml）")
    except zipfile.BadZipFile as e:
        raise DocError("bad_docx", f"不是合法的 docx：{e}")
    xml, tables = _docx_tables(xml)
    out = []
    for p in re.split(r"</w:p>", xml):
        seg = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        seg = re.sub(r"<[^>]+>", "", seg).strip()
        if not seg:
            continue
        m = re.fullmatch(r"%%TBL(\d+)%%", seg)
        if m and int(m.group(1)) < len(tables):
            out.append(tables[int(m.group(1))])
        else:
            out.append(seg)
    text = "\n".join(out)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    meta = {"kind": "docx", "text": text, "pages": None, "scanned": not text}
    if tables:
        meta["tables"] = len(tables)
    return meta


def _image(path: Path, ocr: bool = True) -> dict:
    if not ocr:
        raise DocError("ocr_disabled", "图片需要 OCR 才能读文字")
    if not ocr_ready():
        raise DocError("no_ocr_engine", "本机没有 OCR 引擎（rapidocr_onnxruntime）")
    text, tables = _ocr_file(str(path))
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n…（后面截断）"
    meta = {"kind": "image", "text": text, "pages": 1, "read_pages": 1,
            "scanned": not text.strip(), "ocr": True, "ocr_pages": 1}
    if tables:
        meta["tables"] = tables
    return meta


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
    if d.get("tables"):
        bits.append(f"识别到 {d['tables']} 张表（已按行列还原成 markdown）")
    # 摘要里的「开头」只取正文行：表格行留在下面按表格给，别在这里压成一串 ⏎
    body_lines = [l.strip() for l in (d.get("text") or "").splitlines() if l.strip()]
    if d.get("tables"):
        body_lines = [l for l in body_lines if not l.startswith("|")]
    head_txt = " ⏎ ".join(body_lines)[:head]
    return "，".join(bits) + (f"。开头：{head_txt}" if head_txt else "")
