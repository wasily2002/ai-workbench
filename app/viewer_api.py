"""文件查看接口（P7-1）：预览直链 + 能力协商 + 缺插件自动安装。

- `GET  /api/files/{id}/raw`        原始字节流（inline，供浏览器直接渲染）
- `GET  /api/files/{id}/view-plan`  AI 判断该用哪个查看器、装了没（不产生副作用）
- `POST /api/files/{id}/view`       `auto_install=true` 时缺插件就装，返回可渲染描述
"""
from __future__ import annotations

import io
import os
import time

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from app.db import get_conn
from app.importer import _blob_path
from app.viewer import ensure_catalog_once, ensure_installed, install_state, pick_viewer

router = APIRouter()

TEXT_PREVIEW_LIMIT = 2 * 1024 * 1024


def _file_row(conn, file_id: int, tenant: str | None = None):
    sql = ("SELECT f.id, f.title, f.mime, f.tenant_id, f.source_type, f.current_version_id, "
           "v.blob_sha256, v.size FROM files f "
           "LEFT JOIN file_versions v ON v.id = f.current_version_id "
           "WHERE f.id=? AND f.deleted_at IS NULL")
    params: list = [file_id]
    if tenant is not None:
        # 跨租户一律按 404 处理：不暴露"文件存在但不是你的"
        sql += " AND COALESCE(f.tenant_id,'default')=?"
        params.append(tenant or "default")
    return conn.execute(sql, tuple(params)).fetchone()


def _tenant(request: Request, header: str | None) -> str:
    from app.tenant_ctx import tenant_of
    return tenant_of(request, header)


@router.get("/plugin-assets/viewer_client.js")
def viewer_client():
    """查看器插件的客户端渲染器（清单里的 client_entry 指向它）。"""
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "viewer_client.js"))
    if not os.path.isfile(path):
        raise HTTPException(404, "client_entry_missing")
    return FileResponse(path, media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@router.get("/api/files/{file_id}/text")
def file_text(file_id: int, request: Request, limit: int = Query(200000, ge=1, le=2000000),
              x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    """已抽取的正文（分块拼接），给 view.office / 搜索预览用。"""
    tenant = _tenant(request, x_tenant_id)
    with get_conn() as conn:
        if not _file_row(conn, file_id, tenant):
            raise HTTPException(404, "file_not_found")
        rows = conn.execute(
            "SELECT chunk_text FROM chunks WHERE file_id=? ORDER BY chunk_index",
            (file_id,)).fetchall()
    text = "\n".join((r["chunk_text"] or "") for r in rows)
    truncated = len(text) > limit
    return {"file_id": file_id, "chunks": len(rows), "chars": len(text),
            "truncated": truncated, "text": text[:limit]}


@router.get("/api/files/{file_id}/raw")
def file_raw(file_id: int, request: Request, download: int = Query(0),
             x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    tenant = _tenant(request, x_tenant_id)
    with get_conn() as conn:
        row = _file_row(conn, file_id, tenant)
    if not row:
        raise HTTPException(404, "file_not_found")
    sha = row["blob_sha256"]
    if not sha:
        raise HTTPException(404, "file_has_no_version")
    path = os.path.abspath(_blob_path(sha))
    if not os.path.isfile(path):
        raise HTTPException(410, "blob_file_missing")
    mime = row["mime"] or "application/octet-stream"
    if mime in ("application/octet-stream", "") and row["title"]:
        import mimetypes
        mime = mimetypes.guess_type(row["title"])[0] or "application/octet-stream"
    headers = {"Cache-Control": "private, max-age=60",
               "X-Content-SHA256": sha}
    disp = "attachment" if download else "inline"
    headers["Content-Disposition"] = f"{disp}; filename*=UTF-8''{_quote(row['title'] or sha)}"
    return FileResponse(path, media_type=mime, headers=headers)


def _quote(name: str) -> str:
    from urllib.parse import quote
    return quote(name, safe="")


@router.get("/api/files/{file_id}/sheet")
def file_sheet(file_id: int, request: Request, sheet: int = Query(0, ge=0),
               limit: int = Query(200, ge=1, le=2000),
               x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    """把表格文件解析成二维数组（R200 补 P7-1 的真缺口）。

    此前 `view.sheet` 把 xlsx 当文本读 → 二进制乱码，只能提示"请下载"。
    现在：`.xlsx/.xlsm` 用 openpyxl 只读解析；`.csv/.tsv` 走文本；`.xls` 明确说不支持
    （venv 里没有 xlrd，也不打算为它装依赖——老格式请另存为 xlsx）。
    任何解析失败都如实返回 error + 原因，前端据此退回"直接下载"，不伪造表格。
    """
    tenant = _tenant(request, x_tenant_id)
    with get_conn() as conn:
        row = _file_row(conn, file_id, tenant)
    if not row:
        raise HTTPException(404, "file_not_found")
    sha = row["blob_sha256"]
    path = os.path.abspath(_blob_path(sha)) if sha else ""
    if not path or not os.path.isfile(path):
        return {"ok": False, "error": "blob_file_missing", "detail": "文件字节不在本机（只有索引）"}
    ext = os.path.splitext(row["title"] or "")[1].lower()
    return _read_sheet(path, ext, sheet=sheet, limit=limit, title=row["title"] or "")


MAX_SHEET_CELLS = 20000


def _rows_of(ws, limit: int) -> tuple[list[list[str]], int]:
    rows, seen = [], 0
    for r in ws.iter_rows(values_only=True):
        seen += 1
        if len(rows) >= limit or seen * max(1, len(r)) > MAX_SHEET_CELLS:
            break
        rows.append(["" if c is None else str(c) for c in list(r)[:60]])
    return rows, seen


def _read_sheet(path: str, ext: str, sheet: int = 0, limit: int = 200, title: str = "") -> dict:
    t0 = time.time()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except Exception as e:
            return {"ok": False, "error": "openpyxl_missing", "detail": f"{type(e).__name__}: {e}"}
        try:
            # blob 落盘时是 sha 名（没有扩展名），openpyxl 会按文件名判格式 → 必须喂字节流
            raw = open(path, "rb").read()
            wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception as e:
            return {"ok": False, "error": "sheet_unreadable", "detail": f"{type(e).__name__}: {e}"}
        names = wb.sheetnames
        out = []
        for i, nm in enumerate(names[:12]):
            try:
                rows, seen = _rows_of(wb[nm], limit if i == 0 else min(limit, 50))
            except Exception as e:
                rows, seen = [], 0
                out.append({"name": nm, "rows": [], "error": f"{type(e).__name__}: {e}"})
                continue
            out.append({"name": nm, "rows": rows, "seen": seen,
                        "truncated": seen > len(rows)})
        try:
            wb.close()
        except Exception:
            pass
        return {"ok": True, "kind": "xlsx", "title": title, "sheets": out,
                "sheet_count": len(names), "active": min(sheet, max(0, len(names) - 1)),
                "ms": int((time.time() - t0) * 1000)}
    if ext == ".xls":
        return {"ok": False, "error": "xls_unsupported",
                "detail": ".xls 是老二进制格式，本机没装解析器；另存为 .xlsx 就能预览，或直接下载"}
    if ext in (".csv", ".tsv", ".txt"):
        try:
            raw = open(path, "rb").read(4 * 1024 * 1024).decode("utf-8", "replace")
        except Exception as e:
            return {"ok": False, "error": "read_failed", "detail": f"{type(e).__name__}: {e}"}
        sep = "\t" if ext == ".tsv" else ","
        rows = _parse_delimited(raw, sep)[:limit]
        return {"ok": True, "kind": "csv", "title": title,
                "sheets": [{"name": os.path.basename(title) or "Sheet1", "rows": rows,
                            "seen": len(rows), "truncated": False}],
                "sheet_count": 1, "active": 0, "ms": int((time.time() - t0) * 1000)}
    return {"ok": False, "error": "not_spreadsheet", "detail": f"扩展名 {ext or '无'} 不是表格"}


def _parse_delimited(text: str, sep: str) -> list[list[str]]:
    out, row, cell, q = [], [], "", False
    i = 0
    while i < len(text):
        ch = text[i]
        if q:
            if ch == '"' and i + 1 < len(text) and text[i + 1] == '"':
                cell += '"'
                i += 1
            elif ch == '"':
                q = False
            else:
                cell += ch
        elif ch == '"':
            q = True
        elif ch == sep:
            row.append(cell)
            cell = ""
        elif ch == "\n":
            row.append(cell)
            out.append(row)
            row, cell = [], ""
        elif ch != "\r":
            cell += ch
        i += 1
    if cell or row:
        row.append(cell)
        out.append(row)
    return out


@router.get("/api/files/{file_id}/view-plan")
def view_plan(file_id: int, request: Request,
              x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    tenant = _tenant(request, x_tenant_id)
    with get_conn() as conn:
        row = _file_row(conn, file_id, tenant)
        if not row:
            raise HTTPException(404, "file_not_found")
        return {**_plan(conn, row, tenant), "ok": True}


@router.post("/api/files/{file_id}/view")
def view_file(file_id: int, request: Request,
              auto_install: bool = Query(True),
              x_tenant_id: str = Header(None, alias="X-Tenant-Id")):
    """点开文件：AI 判断 → 缺查看器就装 → 返回怎么渲染。"""
    tenant = _tenant(request, x_tenant_id)
    with get_conn() as conn:
        row = _file_row(conn, file_id, tenant)
        if not row:
            raise HTTPException(404, "file_not_found")
        plan = _plan(conn, row, tenant)
        if not plan["viewer"]:
            return JSONResponse({**plan, "ok": False, "error": "no_viewer_available"}, status_code=200)
        if plan["needs_install"] and auto_install:
            inst = ensure_installed(conn, tenant, plan["viewer"]["plugin_id"], file_id,
                                    reason=plan["viewer"]["reason"])
            plan["install"] = inst
            plan["installed"] = bool(inst.get("installed"))
            plan["enabled"] = bool(inst.get("enabled"))
            plan["needs_install"] = not (inst["installed"] and inst["enabled"])
            plan["auto_installed"] = bool(inst["actions"])
        return {**plan, "ok": plan["viewer"] is not None}


def _plan(conn, row, tenant: str) -> dict:
    ensure_catalog_once(conn)
    choice = pick_viewer(row["mime"], row["title"], row["size"])
    plan = {
        "file": {"id": row["id"], "title": row["title"], "mime": row["mime"],
                 "size": row["size"], "sha256": row["blob_sha256"],
                 "source_type": row["source_type"]},
        "tenant_id": tenant,
        "viewer": choice,
        "installed": False,
        "enabled": False,
        "needs_install": False,
        "auto_installed": False,
        "raw_url": f"/api/files/{row['id']}/raw",
        "download_url": f"/api/files/{row['id']}/raw?download=1",
        "alternatives": [],
    }
    if not choice:
        return plan
    st = install_state(conn, tenant, choice["plugin_id"])
    plan.update(installed=st["installed"], enabled=st["enabled"],
                needs_install=not (st["installed"] and st["enabled"]))
    # 备选：同扩展名能看的其他查看器（例如 CSV 既可用表格也可用文本打开）
    from app.viewer import VIEWER_SPECS, _brief
    import os as _os
    ext = _os.path.splitext(row["title"] or "")[1].lower()
    for spec in VIEWER_SPECS:
        if spec["plugin_id"] == choice["plugin_id"]:
            continue
        if ext and ext in spec["exts"]:
            plan["alternatives"].append(
                {**_brief(spec), "confidence": 0.5, "reason": f"同扩展名 {ext}，可作为备用查看方式"})
    return plan
