# -*- coding: utf-8 -*-
"""附件「直接看」：把 Office 文件在服务端拆成结构化内容，前端就能像看正文一样看它。

为什么需要（R261）：邮箱页点附件只走 `/api/mail/att/{id}/inline`，图片和 PDF 浏览器能自己显示，
xlsx / docx / pptx 只能把二进制按文本吐出来 —— 要么满屏乱码，要么（文件丢了的时候）
把 `{"detail":{"error":"file_gone"…}}` 这段 JSON 原样贴进预览框。

这里只做「读」，不改文件、不落副本：
- xlsx：逐工作表取单元格（公式取缓存值，没缓存就留空），带行列表头位置，超限标 truncated；
- docx：按文档顺序给段落 / 标题 / 列表 / 表格；
- pptx：按页给标题与文字行；
- csv / txt / md / log / json：给文本（前端按 Markdown 或纯文本显示）；
- 图片 / PDF：给 `raw`，前端仍用 inline 让浏览器自己画。
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from app.db import get_conn

MAX_ROWS = 400          # 一个表最多给 400 行
MAX_COLS = 60           # 最多 60 列
MAX_CELL = 400          # 单个单元格最多 400 字
MAX_TEXT = 300_000      # 纯文本最多 30 万字符

SHEET_EXT = {".xlsx", ".xlsm"}
DOC_EXT = {".docx"}
PPT_EXT = {".pptx"}
TEXT_EXT = {".txt", ".md", ".markdown", ".log", ".csv", ".tsv", ".json", ".yml", ".yaml", ".ini", ".toml"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (int, float, bool)):
        return str(v)
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat(sep=" ") if getattr(v, "hour", None) is not None or hasattr(v, "hour") else v.isoformat()
        except TypeError:
            return v.isoformat()
    s = str(v)
    return s[:MAX_CELL] + ("…" if len(s) > MAX_CELL else "")


def _sheet(path: Path) -> dict:
    from openpyxl import load_workbook

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    out = []
    try:
        for ws in wb.worksheets:
            rows = []
            truncated = False
            n_cols = 0
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_ROWS:
                    truncated = True
                    break
                cells = [_cell(c) for c in row[:MAX_COLS]]
                if len(row) > MAX_COLS:
                    truncated = True
                # 去掉尾部全空列，空表不要撑出一片空白
                while cells and cells[-1] == "":
                    cells.pop()
                n_cols = max(n_cols, len(cells))
                rows.append(cells)
            while rows and all(c == "" for c in rows[-1]):
                rows.pop()
            out.append({"name": ws.title, "rows": rows, "n_cols": n_cols,
                        "truncated": truncated})
    finally:
        wb.close()
    return {"ok": True, "kind": "sheet", "sheets": out}


def _xls_sheet(path: Path) -> dict:
    """老的 .xls（Excel 97-2003）走 xlrd 2.x：它只读 xls，xlsx 仍交给 openpyxl。"""
    import xlrd

    bk = xlrd.open_workbook(filename=str(path), on_demand=True)
    out = []
    try:
        for sh in bk.sheets():
            rows, truncated = [], False
            for i in range(sh.nrows):
                if i >= MAX_ROWS:
                    truncated = True
                    break
                if sh.ncols > MAX_COLS:
                    truncated = True
                vals = []
                for j in range(min(sh.ncols, MAX_COLS)):
                    c = sh.cell(i, j)
                    if c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        vals.append("")
                    elif c.ctype == xlrd.XL_CELL_DATE:
                        try:
                            vals.append(xlrd.xldate_as_datetime(c.value, bk.datemode).strftime("%Y-%m-%d %H:%M:%S").replace(" 00:00:00", ""))
                        except Exception:
                            vals.append(_cell(c.value))
                    else:
                        vals.append(_cell(c.value))
                while vals and vals[-1] == "":
                    vals.pop()
                rows.append(vals)
            while rows and all(c == "" for c in rows[-1]):
                rows.pop()
            out.append({"name": sh.name,
                        "rows": rows,
                        "n_cols": max([len(r) for r in rows] or [0]),
                        "truncated": truncated})
    finally:
        try:
            bk.release_resources()
        except Exception:
            pass
    return {"ok": True, "kind": "sheet", "sheets": out}


def _docx(path: Path) -> dict:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    blocks = []
    for child in doc.element.body.iterchildren():
        tag = str(getattr(child, "tag", ""))
        if tag.endswith("}p"):
            p = Paragraph(child, doc)
            t = (p.text or "").strip()
            if not t:
                continue
            style = ((p.style.name if p.style is not None else "") or "").lower()
            if style.startswith("heading") or style.startswith("标题"):
                blocks.append({"t": "h", "text": t})
            elif style.startswith("list") or "列表" in style:
                blocks.append({"t": "li", "text": t})
            else:
                blocks.append({"t": "p", "text": t})
        elif tag.endswith("}tbl"):
            tb = Table(child, doc)
            rows = []
            for r in tb.rows[:MAX_ROWS]:
                rows.append([c.text.strip()[:MAX_CELL] for c in r.cells[:MAX_COLS]])
            blocks.append({"t": "table", "rows": rows})
    return {"ok": True, "kind": "doc", "blocks": blocks,
            "note": "Word 只取文字与表格，图片/批注不在此预览"}


def _pptx(path: Path) -> dict:
    from pptx import Presentation

    prs = Presentation(str(path))
    slides = []
    for i, s in enumerate(prs.slides, 1):
        title, lines = "", []
        for sh in s.shapes:
            if not getattr(sh, "has_text_frame", False):
                continue
            txt = (sh.text_frame.text or "").strip()
            if not txt:
                continue
            if not title and (sh == s.shapes.title if getattr(s, "shapes", None) else False):
                title = txt.split("\n")[0][:120]
                rest = txt.split("\n")[1:]
                lines.extend([x.strip() for x in rest if x.strip()])
            else:
                lines.extend([x.strip() for x in txt.split("\n") if x.strip()])
        slides.append({"i": i, "title": title or f"第 {i} 页", "lines": lines[:60]})
    return {"ok": True, "kind": "ppt", "slides": slides,
            "note": "PPT 只取文字框里的字，图形与图片不在此预览"}


def _text(path: Path, ext: str) -> dict:
    raw = path.read_bytes()[:MAX_TEXT * 4]
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            s = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        s = raw.decode("utf-8", "replace")
    truncated = len(s) > MAX_TEXT
    s = s[:MAX_TEXT]
    if ext in {".csv", ".tsv"}:
        try:
            delim = "\t" if ext == ".tsv" else ","
            rows = [[c[:MAX_CELL] for c in r[:MAX_COLS]]
                    for r in list(csv.reader(io.StringIO(s), delimiter=delim))[:MAX_ROWS]]
            return {"ok": True, "kind": "sheet",
                    "sheets": [{"name": path.name, "rows": rows,
                                "n_cols": max([len(r) for r in rows] or [0]),
                                "truncated": truncated or len(rows) >= MAX_ROWS}]}
        except Exception:
            pass
    return {"ok": True, "kind": "text", "text": s, "truncated": truncated}


def view(att_id: int) -> dict:
    from app.mail_client import att_path

    p, a = att_path(att_id)
    if not p:
        return {"ok": False, **a, "att_id": int(att_id),
                "filename": (a.get("filename") or "")}
    name = a.get("filename") or p.name
    ext = Path(name).suffix.lower() or p.suffix.lower()
    mime = (a.get("mime") or "").lower()
    base = {"ok": True, "att_id": int(att_id), "filename": name, "mime": mime,
            "size": p.stat().st_size}
    try:
        if ext in SHEET_EXT:
            return {**base, **_sheet(p)}
        if ext == ".xls":
            return {**base, **_xls_sheet(p)}
        if ext in DOC_EXT:
            return {**base, **_docx(p)}
        if ext in PPT_EXT:
            return {**base, **_pptx(p)}
        if ext in TEXT_EXT:
            return {**base, **_text(p, ext)}
        if ext in IMG_EXT or mime.startswith("image/"):
            return {**base, "kind": "raw", "raw_kind": "image"}
        if ext == ".pdf" or mime == "application/pdf":
            return {**base, "kind": "raw", "raw_kind": "pdf"}
        return {**base, "ok": False, "error": "unsupported",
                "hint": "这类文件不能在页面里直接看，点「下载」或「存到文件」再打开。"}
    except Exception as e:  # 损坏的文件不该把预览框打成白屏
        return {**base, "ok": False, "error": "parse_failed",
                "hint": f"解析失败：{type(e).__name__}: {e}"}


def refetch(att_id: int) -> dict:
    """这封信的附件文件丢了时，从邮箱服务器把整封信再拉一次（不新建邮件记录）。"""
    with get_conn() as c:
        a = c.execute("SELECT * FROM mail_atts WHERE id=?", (att_id,)).fetchone()
    if not a:
        return {"ok": False, "error": "not_found"}
    msg_id = int(a["msg_id"])
    from app import mail_api

    r = mail_api.mail_refetch(msg_id)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "refetch_failed", **r}
    # 重新落盘后 att 行会被 INSERT OR REPLACE 覆盖（id 可能变），按「同序号 + 同名」找回来
    with get_conn() as c:
        row = c.execute("""SELECT id, path FROM mail_atts
                           WHERE msg_id=? AND filename=? ORDER BY id DESC LIMIT 1""",
                        (msg_id, a["filename"])).fetchone()
    new_id = int(row["id"]) if row else att_id
    ok_file = bool(row and Path(row["path"] or "").exists())
    return {"ok": True, "att_id": new_id, "msg_id": msg_id, "atts": r.get("atts", 0),
            "file_ok": ok_file}


def dump_json(att_id: int) -> dict:
    """导出这份附件解析结果，方便留档/贴给别人。"""
    v = view(att_id)
    if v.get("kind") in ("sheet", "doc", "ppt", "text"):
        return {"ok": True, "filename": v.get("filename"), "data": v}
    return {"ok": False, "error": v.get("error") or "unsupported",
            "hint": v.get("hint") or "这个类型没有可导出的结构化内容"}
