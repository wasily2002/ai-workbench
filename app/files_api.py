import os
import tempfile
import uuid

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, Header, Request
from app.db import get_conn
from app.importer import import_file
from app.tenant_ctx import tenant_of

router = APIRouter()

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@router.post("/api/files/upload")
async def upload_files(request: Request,
                       files: list[UploadFile] = File(...),
                       x_tenant_id: str = Header(None, alias="X-Tenant-Id"),
                       world_id: str = Query(None)):
    """浏览器上传（多文件）：落临时目录 → import_file → 删除临时文件。

    与 /api/files/import 的区别是不依赖服务器可见路径，前端可直接拖拽上传。
    v4.0：按 X-Tenant-Id 落租户，`:world_id` 指定时直接进该世界，否则按默认图书馆自动归档。
    R200：没有显式租户头时按登录用户解析（与 viewer_api 的预览同一口径），
    否则「页面里传进来的文件，点开预览却 404」。
    """
    tenant = tenant_of(request, x_tenant_id)
    results = []
    tmpdir = os.path.join(tempfile.gettempdir(), "wb_uploads")
    os.makedirs(tmpdir, exist_ok=True)
    for uf in files:
        name = os.path.basename(uf.filename or "upload.bin")
        ext = os.path.splitext(name)[1][:16]
        # 用子目录保留原始文件名：import_file 以 basename 作为文件标题
        sub = os.path.join(tmpdir, uuid.uuid4().hex)
        os.makedirs(sub, exist_ok=True)
        tmp = os.path.join(sub, name if name else f"upload{ext}")
        size = 0
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = await uf.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, f"file_too_large:{name}")
                    out.write(chunk)
            r = import_file(tmp, source_type="upload",
                            tenant_id=tenant, world_id=world_id)
            r["name"] = name
            r["size"] = size
            results.append(r)
        except HTTPException as e:
            results.append({"ok": False, "name": name, "reason": e.detail})
        except Exception as e:  # 单个文件失败不影响其余
            results.append({"ok": False, "name": name, "reason": str(e)})
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
                if os.path.isdir(sub):
                    os.rmdir(sub)
            except OSError:
                pass
    return {"uploaded": sum(1 for r in results if r.get("ok")), "results": results}

@router.get("/api/files/list")
def list_files(source_type: str = None, limit: int = 100):
    with get_conn() as conn:
        sql = "SELECT id, title, mime, source_type, created_at FROM files WHERE deleted_at IS NULL"
        params = []
        if source_type: sql += " AND source_type=?"; params.append(source_type)
        sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

@router.get("/api/files/{file_id}/versions")
def file_versions(file_id: int):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM file_versions WHERE file_id=? ORDER BY id DESC", (file_id,)).fetchall()]

@router.get("/api/files/{file_id}/versions/{version_id}/chunk")
def get_chunk(file_id: int, version_id: int, chunk: int = Query(..., alias="chunk")):
    with get_conn() as conn:
        r = conn.execute("SELECT chunk_text, start_offset, end_offset FROM chunks WHERE file_id=? AND version_id=? AND chunk_index=?",
                         (file_id, version_id, chunk)).fetchone()
    if not r: raise HTTPException(404, "chunk_not_found")
    return dict(r)

@router.delete("/api/files/{file_id}")
def delete_file(file_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE files SET deleted_at=datetime('now') WHERE id=?", (file_id,)); conn.commit()
    return {"id": file_id, "status": "deleted"}

@router.post("/api/files/{file_id}/restore")
def restore_file(file_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE files SET deleted_at=NULL WHERE id=?", (file_id,)); conn.commit()
    return {"id": file_id, "status": "restored"}

@router.get("/api/trash")
def trash():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM files WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC").fetchall()]
